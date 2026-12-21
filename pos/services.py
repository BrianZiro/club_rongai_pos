from django.core.exceptions import ValidationError
from django.db import transaction
from .models import AuditLog, CashShift, Product, Sale, SaleItem, StockMovement

@transaction.atomic
def move_stock(product_id, change, reason, user, kind="adjustment"):
    p = Product.objects.select_for_update().get(pk=product_id)
    after = p.quantity + change
    if after < 0:
        raise ValidationError(f"Only {p.quantity} bottles of {p} in stock.")
    StockMovement.objects.create(product=p, kind=kind, change=change, before=p.quantity, after=after, reason=reason, user=user)
    p.quantity = after
    p.save(update_fields=["quantity"])
    if kind not in ("sale", "release"):
        audit(user, "stock", f"{p}: {kind} {change}, now {after}. {reason}")
    return p

def audit(user, action, detail, ip=None):
    AuditLog.objects.create(user=user, action=action, detail=detail[:300], ip=ip)

@transaction.atomic
def create_sale(token, cart, user, method="cash", received=0, phone=""):
    """Returns (sale, created). M-Pesa sales hold their stock while pending."""
    shift = CashShift.objects.select_for_update().filter(user=user, closed=None).first()
    existing = Sale.objects.filter(token=token, cashier=user).first()
    if existing:
        return existing, False
    if not shift:
        raise ValidationError("Open a shift before selling.")
    if not cart or any(q <= 0 for q in cart.values()):
        raise ValidationError("Add at least one bottle.")
    items = list(Product.objects.select_for_update().filter(pk__in=cart, active=True).order_by("pk"))
    if len(items) != len(cart):
        raise ValidationError("A product is no longer available.")
    total = sum(p.selling_price * cart[p.pk] for p in items)
    if method == "cash" and received < total:
        raise ValidationError(f"Cash received is less than KES {total}.")
    if method == "mpesa" and total != int(total):
        raise ValidationError("M-Pesa needs a total in whole shillings.")
    sale = Sale.objects.create(token=token, cashier=user, shift=shift, total=total, method=method, phone=phone,
                               received=received if method == "cash" else total,
                               status="paid" if method == "cash" else "pending")
    for p in items:
        move_stock(p.pk, -cart[p.pk], f"Sale {sale.number}", user, "sale")
        SaleItem.objects.create(sale=sale, product=p, name=str(p), quantity=cart[p.pk],
                                price=p.selling_price, cost=p.buying_price)
    audit(user, "sale", f"{sale.number} {method} KES {total}")
    return sale, True

def cash_sale(token, cart, received, user):
    return create_sale(token, cart, user, "cash", received)[0]

@transaction.atomic
def settle(sale_id, success, receipt=None, note=""):
    """Safe to call repeatedly: only a pending sale can change."""
    sale = Sale.objects.select_for_update().get(pk=sale_id)
    if sale.status != "pending":
        if success and sale.status == "failed":
            audit(None, "payment_check", f"{sale.number} paid after failing: {receipt}. Refund or reconcile.")
        elif success and receipt and not sale.mpesa_receipt:
            sale.mpesa_receipt = receipt
            sale.save(update_fields=["mpesa_receipt"])
        return
    sale.status = "paid" if success else "failed"
    sale.mpesa_receipt = receipt
    sale.save(update_fields=["status", "mpesa_receipt"])
    if not success:
        for i in sale.items.order_by("product_id"):
            move_stock(i.product_id, i.quantity, f"Released {sale.number}", sale.cashier, "release")
    audit(None, "payment", f"{sale.number} {sale.status} {receipt or note}")
