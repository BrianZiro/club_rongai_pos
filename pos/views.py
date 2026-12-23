import json
import uuid
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, F, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django.http import HttpResponse, JsonResponse
from . import analytics, mpesa
from .forms import PaymentChannelForm, ProductForm, StockForm
from .models import CashShift, Product, Payment, PaymentChannel, Sale, SaleItem, StockMovement, StoreSettings, User
from .services import audit, create_sale, move_stock, record_result, resolve_channel, settle

def visible_sales(user):
    qs = Sale.objects.all()
    return qs if user.has_perm("pos.view_all_sales") else qs.filter(cashier=user)

@login_required
def dashboard(request):
    user, today = request.user, timezone.localdate()
    days = int(request.GET["days"]) if request.GET.get("days") in ("7", "14", "30", "90") else 14
    start = today - timedelta(days=days - 1)
    seen = visible_sales(user)
    paid = seen.filter(status="paid")
    period = paid.filter(created__date__range=(start, today))
    todays = paid.filter(created__date=today)
    profit = user.has_perm("pos.view_profit")
    total = lambda qs: qs.aggregate(t=Sum("total"))["t"] or 0
    ctx = {"days": days, "ranges": (7, 14, 30, 90), "profit": profit,
           "today_total": total(todays), "today_count": todays.count(), "all_total": total(paid), "all_count": paid.count(),
           "period_total": total(period), "period_count": period.count(), "pending": seen.filter(status="pending").count(),
           "recent": seen.select_related("cashier").order_by("-pk")[:8],
           "charts": analytics.build(SaleItem.objects.filter(sale__in=period), start, today, profit)}
    ctx["avg"] = ctx["period_total"] / ctx["period_count"] if ctx["period_count"] else 0
    if profit:
        ctx["today_profit"] = SaleItem.objects.filter(sale__in=todays).aggregate(p=Sum((F("price") - F("cost")) * F("quantity")))["p"] or 0
    if user.has_perm("pos.view_product"):
        ctx["low"] = Product.objects.filter(active=True, quantity__lte=F("reorder_level")).order_by("quantity")[:8]
        ctx["charts"]["stock"] = analytics.stock(profit)
    if user.has_perm("pos.view_all_sales"):
        ctx["open_shifts"] = CashShift.objects.filter(closed=None).select_related("user")
    return render(request, "dashboard.html", ctx)

@login_required
@permission_required("pos.view_product", raise_exception=True)
def products(request):
    q = request.GET.get("q", "")
    return render(request, "products.html", {"products": Product.objects.filter(Q(name__icontains=q) | Q(sku__icontains=q) | Q(barcode__icontains=q) | Q(brand__icontains=q)), "q": q})

@login_required
@permission_required("pos.manage_channels", raise_exception=True)
def channels(request, pk=None):
    channel = get_object_or_404(PaymentChannel, pk=pk) if pk else None
    form = PaymentChannelForm(request.POST or None, instance=channel)
    if form.is_valid():
        item = form.save()
        audit(request.user, "payment_channel", f"{item.name} {'updated' if channel else 'created'}; active={item.active}")
        messages.success(request, "Payment channel saved.")
        return redirect("channels")
    return render(request, "channels.html", {"form": form, "rows": PaymentChannel.objects.all(), "editing": channel})

@login_required
def product_form(request, pk=None):
    user = request.user
    if not user.has_perm("pos.change_product" if pk else "pos.add_product"):
        raise PermissionDenied
    product = get_object_or_404(Product, pk=pk) if pk else None
    form = ProductForm(request.POST or None, instance=product, can_price=user.has_perm("pos.change_product_price"))
    if form.is_valid():
        with transaction.atomic():
            if pk:
                form.instance.save(update_fields=list(ProductForm.Meta.fields))
            else:
                saved = form.save()
                if qty := form.cleaned_data["opening_stock"]:
                    move_stock(saved.pk, qty, "Opening stock", user, "opening")
        audit(user, "product", f"{form.instance}: buy {form.instance.buying_price}, sell {form.instance.selling_price}, changed {', '.join(form.changed_data)}")
        messages.success(request, "Product saved.")
        return redirect("products")
    return render(request, "form.html", {"form": form, "title": "Edit product" if pk else "Add new product",
                                         "submit_label": "Update product" if pk else "Add product", "product_form": True})

@login_required
@require_POST
@permission_required("pos.delete_product", raise_exception=True)
def product_delete(request, pk):
    product = get_object_or_404(Product, pk=pk)
    if SaleItem.objects.filter(product=product).exists() or StockMovement.objects.filter(product=product).exists():
        messages.error(request, "This product has transaction history. Deactivate it instead of deleting it.")
    else:
        name = product.name
        product.delete()
        audit(request.user, "product_delete", name)
        messages.success(request, "Product deleted.")
    return redirect("products")

@login_required
@permission_required("pos.manage_inventory", raise_exception=True)
def stock(request, pk):
    product = get_object_or_404(Product, pk=pk)
    form = StockForm(request.POST or None)
    if form.is_valid():
        try:
            d = form.cleaned_data
            n = d["change"] if d["kind"] == "adjustment" else abs(d["change"]) * (-1 if d["kind"] in ("damaged", "deduction") else 1)
            move_stock(pk, n, d["reason"], request.user, d["kind"])
            messages.success(request, "Stock updated.")
            return redirect("products")
        except ValidationError as e:
            form.add_error(None, e)
    return render(request, "form.html", {"form": form, "title": f"Stock for {product} ({product.quantity} now)"})

@login_required
@permission_required("pos.add_sale", raise_exception=True)
def sell(request):
    token = request.POST.get("token") or str(uuid.uuid4())
    if request.method == "POST":
        try:
            cart = {int(k[4:]): int(v) for k, v in request.POST.items() if k.startswith("qty_") and v not in ("", "0")}
            method = "mpesa" if request.POST.get("method") == "mpesa" else "cash"
            phone, received, channel = "", Decimal(0), None
            if method == "mpesa":
                channel = resolve_channel(request.user, request.POST.get("channel"))
                if channel.provider != "safaricom" or channel.kind == "bank":
                    method = "bank"
                else:
                    phone = mpesa.clean_phone(request.POST.get("phone", ""))
            else:
                received = Decimal(request.POST.get("received", ""))
                if not received.is_finite():
                    raise InvalidOperation
            sale, created = create_sale(uuid.UUID(token), cart, request.user, method, received, phone)
            if created and channel:
                start_push(request, sale, channel)
            return redirect("receipt", sale.pk)
        except (ValueError, InvalidOperation):
            messages.error(request, "Enter whole bottles and a valid cash amount.")
        except ValidationError as e:
            messages.error(request, e.messages[0])
    return render(request, "sell.html", {"token": token, "products": Product.objects.filter(active=True, quantity__gt=0), **channel_context(request.user)})

@login_required
def receipt(request, pk):
    return render(request, "receipt.html", {"sale": get_object_or_404(visible_sales(request.user), pk=pk),
                                             "store": StoreSettings.objects.first() or StoreSettings()})

@login_required
@permission_required("pos.manage_settings", raise_exception=True)
def settings_page(request):
    store = StoreSettings.objects.first() or StoreSettings.objects.create()
    if request.method == "POST":
        store.served_by = request.POST.get("served_by", "").strip()[:80] or "Club Rongai"
        store.save()
        audit(request.user, "settings", f"Receipt served-by label set to {store.served_by}")
        messages.success(request, "Settings saved.")
        return redirect("settings")
    return render(request, "settings.html", {"store": store})

def channel_context(user):
    own = user.channel if user.channel_id and user.channel.active else None
    pick = PaymentChannel.objects.filter(active=True) if not own and (user.is_superuser or user.has_perm("pos.manage_channels")) else None
    return {"own": own, "channels": pick}

def start_push(request, sale, channel):
    pay = Payment.objects.create(sale=sale, user=request.user, channel=channel, channel_name=channel.name, kind=channel.kind,
                                 provider=channel.provider, destination=channel.destination,
                                 business_number=channel.destination if channel.provider == "equity" else "",
                                 account_number=channel.account_number, integration=channel.integration,
                                 phone=sale.phone, amount=sale.total)
    audit(request.user, "payment_initiated", f"{sale.number}: {channel.name} ({channel.kind}) {channel.destination}, KES {sale.total}")
    if channel.kind == "bank":
        Payment.objects.filter(pk=pay.pk).update(status="pending")
        return
    try:
        if channel.provider != "safaricom":
            Payment.objects.filter(pk=pay.pk).update(status="pending")
            return
        data = mpesa.stk_push(sale, channel)
        if data.get("ResponseCode") != "0":
            record_result(sale.pk, pay.pk, "failed", reason=data.get("ResponseDescription", "Rejected by M-Pesa"))
            messages.error(request, "M-Pesa rejected the request.")
        else:
            # update() so a fast callback's result is not overwritten
            Payment.objects.filter(pk=pay.pk, status="initiated").update(status="pending")
            Payment.objects.filter(pk=pay.pk, checkout_id=None).update(checkout_id=data["CheckoutRequestID"], merchant_id=data.get("MerchantRequestID", ""))
            Sale.objects.filter(pk=sale.pk).update(checkout_id=data["CheckoutRequestID"])
    except ValidationError as e:  # setup problem: nothing was sent
        record_result(sale.pk, pay.pk, "failed", reason=e.messages[0])
        messages.error(request, e.messages[0])
    except Exception:
        # The prompt may still have reached the phone, so keep the stock held and let the result decide.
        Payment.objects.filter(pk=pay.pk, status="initiated").update(status="unknown", reason="No clear reply from M-Pesa")
        audit(request.user, "payment_check", f"{sale.number}: no clear reply from M-Pesa")
        messages.error(request, "No clear reply from M-Pesa. Do not charge again; check this sale's status.")

@csrf_exempt
@require_POST
def callback(request, pk, sig):
    if not constant_time_compare(sig, mpesa.signature(pk)):
        raise PermissionDenied
    try:
        data = json.loads(request.body)["Body"]["stkCallback"]
        success = str(data["ResultCode"]) == "0"
        items = {i["Name"]: i.get("Value") for i in data.get("CallbackMetadata", {}).get("Item", [])}
        checkout = data["CheckoutRequestID"]
        amount = Decimal(str(items["Amount"])) if success else None
        receipt = str(items["MpesaReceiptNumber"]) if success else None
    except (ValueError, KeyError, TypeError, AttributeError, InvalidOperation):
        return JsonResponse({"ResultCode": 1, "ResultDesc": "Bad request"}, status=400)
    sale = get_object_or_404(Sale, pk=pk, method="mpesa")
    pay = sale.payments.filter(checkout_id=checkout).first() or sale.payments.filter(checkout_id=None).order_by("-pk").first()
    if not sale.payments.exists():  # sale started before channels existed
        if (sale.checkout_id and sale.checkout_id != checkout) or (success and amount != sale.total):
            audit(None, "payment_check", f"{sale.number}: callback does not match")
        else:
            settle(pk, success, receipt, data.get("ResultDesc", ""))
    elif not pay or (success and amount != pay.amount):
        audit(None, "payment_check", f"{sale.number}: callback does not match")
    else:
        status = "successful" if success else "cancelled" if str(data["ResultCode"]) == "1032" else "failed"
        record_result(pk, pay.pk, status, receipt, data.get("ResultDesc", ""), checkout)
    return JsonResponse({"ResultCode": 0, "ResultDesc": "Accepted"})

@login_required
@require_POST
def check(request, pk):
    sale = get_object_or_404(visible_sales(request.user), pk=pk, status="pending")
    pay = sale.payments.exclude(kind="bank").last()
    try:
        code = str(mpesa.query(sale, pay.channel)["ResultCode"]) if pay and sale.checkout_id else None
    except Exception:
        code = None
    if code is None:
        messages.error(request, "No result from M-Pesa yet.")
    else:
        record_result(pk, pay.pk, "successful" if code == "0" else "cancelled" if code == "1032" else "failed", reason="Status query")
    return redirect("receipt", pk)

@login_required
def shifts(request):
    mine = CashShift.objects.filter(user=request.user, closed=None).first()
    if request.method == "POST":
        if not request.user.has_perm("pos.add_sale"):
            raise PermissionDenied
        try:
            amount = Decimal(request.POST.get("amount", ""))
            if not amount.is_finite() or not 0 <= amount < 10**9:
                raise InvalidOperation
        except InvalidOperation:
            messages.error(request, "Enter a valid cash amount.")
        else:
            with transaction.atomic():
                if request.POST.get("action") == "close" and mine:
                    shift = CashShift.objects.select_for_update().get(pk=mine.pk)
                    if shift.closed is None:
                        shift.closed, shift.counted = timezone.now(), amount
                        shift.save()
                        audit(request.user, "shift_close", f"Shift {shift.pk} counted {amount}, difference {shift.difference}")
                elif request.POST.get("action") == "open" and not mine:
                    CashShift.objects.get_or_create(user=request.user, closed=None, defaults={"opening": amount})
                    audit(request.user, "shift_open", f"Opening cash {amount}")
        return redirect("shifts")
    rows = CashShift.objects.order_by("-pk")
    if not request.user.has_perm("pos.view_all_sales"):
        rows = rows.filter(user=request.user)
    return render(request, "shifts.html", {"mine": mine, "shifts": rows[:30]})

@login_required
@permission_required("pos.view_product", raise_exception=True)
def movements(request):
    rows = StockMovement.objects.select_related("product", "user").order_by("-pk")[:300]
    return render(request, "movements.html", {"rows": rows})

@login_required
def sales(request):
    rows = visible_sales(request.user).select_related("cashier").order_by("-pk")[:300]
    return render(request, "sales.html", {"rows": rows})

@login_required
def payments(request):
    g = request.GET
    rows = Payment.objects.filter(sale__in=visible_sales(request.user)).select_related("user", "sale")
    for key, field in (("channel", "channel_id"), ("employee", "user_id")):
        if g.get(key, "").isdigit():
            rows = rows.filter(**{field: g[key]})
    if g.get("status") in ("initiated", "pending", "successful", "failed", "cancelled", "unknown"):
        rows = rows.filter(status=g["status"])
    if g.get("receipt"):
        rows = rows.filter(receipt__icontains=g["receipt"])
    for key, op in (("start", "gte"), ("end", "lte")):
        try:
            rows = rows.filter(**{f"created__date__{op}": date.fromisoformat(g.get(key, ""))})
        except ValueError:
            pass
    totals = rows.filter(status="successful").values("channel_name", "destination").annotate(total=Sum("amount"), n=Count("pk"))
    return render(request, "payments.html", {"rows": rows.order_by("-pk")[:300], "totals": totals, "channels": PaymentChannel.objects.all(),
                                             "people": User.objects.all(), "statuses": ["pending", "successful", "failed", "cancelled", "unknown"]})

@login_required
def pay_status(request, pk):
    sale = get_object_or_404(visible_sales(request.user), pk=pk)
    pay = sale.payments.last()
    return JsonResponse({"sale": sale.status, "pay": pay.status if pay else "", "reason": pay.reason if pay else ""})

@login_required
@require_POST
@permission_required("pos.manage_payments", raise_exception=True)
def bank_confirm(request, pk):
    sale = get_object_or_404(Sale, pk=pk, status="pending")
    pay = sale.payments.filter(kind="bank").last()
    ref = request.POST.get("reference", "").strip()[:30]
    if not pay or not ref or Payment.objects.filter(receipt=ref).exists():
        messages.error(request, "Enter a bank reference that has not been used before.")
    else:
        pay.confirmed_by = request.user
        pay.save(update_fields=["confirmed_by"])
        record_result(sale.pk, pay.pk, "successful", ref, f"Confirmed by {request.user.username}")
        audit(request.user, "bank_confirm", f"{sale.number} {ref}")
    return redirect("receipt", pk)

@login_required
@require_POST
@permission_required("pos.manage_payments", raise_exception=True)
def release(request, pk):
    sale = get_object_or_404(Sale, pk=pk, status="pending", created__lt=timezone.now() - timedelta(minutes=5))
    settle(sale.pk, False, note=f"released by {request.user.username}")
    audit(request.user, "payment_release", sale.number)
    return redirect("receipt", pk)

def service_worker(request):
    # Only the offline page and icon are cached. Signed-in pages are never stored.
    js = """const C='pos-v1',A=['/static/offline.html','/static/icons/192.png'];
self.addEventListener('install',e=>e.waitUntil(caches.open(C).then(c=>c.addAll(A))));
self.addEventListener('fetch',e=>{if(e.request.mode==='navigate')e.respondWith(fetch(e.request).catch(()=>caches.match(A[0])))});"""
    return HttpResponse(js, content_type="application/javascript")
