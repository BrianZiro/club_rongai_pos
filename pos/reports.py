import csv
from datetime import date
from django.contrib.auth.decorators import login_required, permission_required
from django.db.models import Count, F, Sum
from django.db.models.functions import TruncDate
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone
from . import analytics
from .models import Product, SaleItem, User
from .views import visible_sales

def safe(value):
    """Stop spreadsheet apps treating typed text as a formula."""
    return "'" + value if isinstance(value, str) and value[:1] in "=+-@" else value

@login_required
@permission_required("pos.view_reports", raise_exception=True)
def reports(request):
    g, today = request.GET, timezone.localdate()

    def day(name, default):
        try:
            return date.fromisoformat(g.get(name, ""))
        except ValueError:
            return default

    start, end = day("start", today.replace(day=1)), day("end", today)
    items = SaleItem.objects.filter(sale__in=visible_sales(request.user).filter(status="paid", created__date__range=(start, end)))
    if g.get("cashier", "").isdigit():
        items = items.filter(sale__cashier_id=g["cashier"])
    if g.get("method") in ("cash", "mpesa", "bank"):
        items = items.filter(sale__method=g["method"])
    if g.get("product", "").isdigit():
        items = items.filter(product_id=g["product"])
    if g.get("category"):
        items = items.filter(product__category=g["category"])
    profit = request.user.has_perm("pos.view_profit")
    money = dict(bottles=Sum("quantity"), sales=Sum(F("price") * F("quantity")))
    if profit:
        money["profit"] = Sum((F("price") - F("cost")) * F("quantity"))
    if g.get("export") in ("csv", "xlsx"):
        head = ["Receipt", "Date", "Cashier", "Method", "Product", "Bottles", "Amount"] + (["Profit"] if profit else [])
        rows = [head]
        for i in items.select_related("sale__cashier").order_by("sale_id"):
            row = [i.sale.number, timezone.localtime(i.sale.created).strftime("%Y-%m-%d %H:%M"), i.sale.cashier.username,
                   i.sale.method, i.name, i.quantity, i.subtotal] + ([(i.price - i.cost) * i.quantity] if profit else [])
            rows.append([safe(c) for c in row])
        response = HttpResponse(content_type="text/csv" if g["export"] == "csv" else
                                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        response["Content-Disposition"] = f"attachment; filename=sales_{start}_{end}.{g['export']}"
        if g["export"] == "csv":
            csv.writer(response).writerows(rows)
        else:
            from openpyxl import Workbook
            book = Workbook()
            for row in rows:
                book.active.append(row)
            book.save(response)
        return response
    daily = list(items.annotate(d=TruncDate("sale__created")).values("d").annotate(**money).order_by("d"))
    ctx = {"start": start, "end": end, "profit": profit, "total": items.aggregate(**money),
           "products": items.values("name").annotate(**money).order_by("-sales"),
           "staff": items.values("sale__cashier__username").annotate(n=Count("sale", distinct=True), **money),
           "methods": items.values("sale__method").annotate(**money),
           "chart": {"labels": [str(r["d"]) for r in daily], "values": [float(r["sales"]) for r in daily]},
           "cashiers": User.objects.all(), "all_products": Product.objects.all(),
           "categories": Product.objects.exclude(category="").values_list("category", flat=True).distinct().order_by("category"),
           "query": g.urlencode()}
    ctx["charts"] = analytics.build(items, start, end, profit)
    if request.user.has_perm("pos.view_product"):
        ctx["charts"]["stock"] = analytics.stock(profit)
    if profit:
        ctx["value"] = Product.objects.aggregate(t=Sum(F("quantity") * F("buying_price")))["t"] or 0
    return render(request, "reports.html", ctx)
