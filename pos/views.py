import json
import uuid
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import F, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django.http import HttpResponse, JsonResponse
from . import mpesa
from .forms import ProductForm, StockForm
from .models import CashShift, Product, Sale, SaleItem, StockMovement
from .services import audit, create_sale, move_stock, settle

def visible_sales(user):
    qs = Sale.objects.all()
    return qs if user.has_perm("pos.view_all_sales") else qs.filter(cashier=user)

@login_required
def dashboard(request):
    sales = visible_sales(request.user)
    today = sales.filter(status="paid", created__date=timezone.localdate())
    ctx = {"total": today.aggregate(t=Sum("total"))["t"] or 0, "count": today.count(),
           "recent": sales.order_by("-pk")[:10],
           "low": Product.objects.filter(active=True, quantity__lte=F("reorder_level"))}
    if request.user.has_perm("pos.view_profit"):
        ctx["profit"] = SaleItem.objects.filter(sale__in=today).aggregate(
            p=Sum((F("price") - F("cost")) * F("quantity")))["p"] or 0
    days = [timezone.localdate() - timedelta(days=n) for n in range(6, -1, -1)]
    paid = sales.filter(status="paid")
    ctx["chart"] = {"labels": [d.strftime("%a %d") for d in days],
                    "values": [float(paid.filter(created__date=d).aggregate(t=Sum("total"))["t"] or 0) for d in days]}
    ctx["methods"] = {m: today.filter(method=m).aggregate(t=Sum("total"))["t"] or 0 for m in ("cash", "mpesa")}
    ctx["best"] = SaleItem.objects.filter(sale__in=paid).values("name").annotate(n=Sum("quantity")).order_by("-n")[:5]
    if request.user.has_perm("pos.view_product"):
        stock_qs = Product.objects.filter(active=True)
        ctx["stock"] = stock_qs.aggregate(bottles=Sum("quantity"), value=Sum(F("quantity") * F("buying_price")))
        ctx["moves"] = StockMovement.objects.select_related("product").order_by("-pk")[:8]
    if request.user.has_perm("pos.view_all_sales"):
        ctx["open_shifts"] = CashShift.objects.filter(closed=None).select_related("user")
    return render(request, "dashboard.html", ctx)

@login_required
@permission_required("pos.view_product", raise_exception=True)
def products(request):
    q = request.GET.get("q", "")
    return render(request, "products.html", {"products": Product.objects.filter(Q(name__icontains=q) | Q(sku__icontains=q) | Q(barcode__icontains=q) | Q(brand__icontains=q)), "q": q})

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
    return render(request, "form.html", {"form": form, "title": "Edit product" if pk else "Add product"})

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
            phone, received = "", Decimal(0)
            if method == "mpesa":
                phone = mpesa.clean_phone(request.POST.get("phone", ""))
            else:
                received = Decimal(request.POST.get("received", ""))
                if not received.is_finite():
                    raise InvalidOperation
            sale, created = create_sale(uuid.UUID(token), cart, request.user, method, received, phone)
            if created and method == "mpesa":
                start_push(request, sale)
            return redirect("receipt", sale.pk)
        except (ValueError, InvalidOperation):
            messages.error(request, "Enter whole bottles and a valid cash amount.")
        except ValidationError as e:
            messages.error(request, e.messages[0])
    return render(request, "sell.html", {"token": token, "products": Product.objects.filter(active=True, quantity__gt=0)})

@login_required
def receipt(request, pk):
    return render(request, "receipt.html", {"sale": get_object_or_404(visible_sales(request.user), pk=pk)})

def start_push(request, sale):
    try:
        data = mpesa.stk_push(sale)
        if data.get("ResponseCode") != "0":
            settle(sale.pk, False, note="push rejected")
            messages.error(request, "M-Pesa rejected the request.")
        else:
            # update() so a fast callback's status is not overwritten
            Sale.objects.filter(pk=sale.pk).update(checkout_id=data["CheckoutRequestID"])
    except Exception:
        # Outcome unknown (the phone may still be prompted), so keep the stock held.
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
    if (sale.checkout_id and sale.checkout_id != checkout) or (success and amount != sale.total):
        audit(None, "payment_check", f"{sale.number}: callback does not match")
    else:
        settle(pk, success, receipt, data.get("ResultDesc", ""))
    return JsonResponse({"ResultCode": 0, "ResultDesc": "Accepted"})

@login_required
@require_POST
def check(request, pk):
    sale = get_object_or_404(visible_sales(request.user), pk=pk, status="pending")
    try:
        code = str(mpesa.query(sale)["ResultCode"]) if sale.checkout_id else None
    except Exception:
        code = None
    if code is None:
        messages.error(request, "No result from M-Pesa yet.")
    else:
        settle(pk, code == "0", note="status query")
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
def payments(request):
    rows = visible_sales(request.user).select_related("cashier").order_by("-pk")[:300]
    return render(request, "payments.html", {"rows": rows})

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
