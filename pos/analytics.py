from datetime import timedelta
from django.db.models import Count, F, Sum
from django.db.models.functions import ExtractHour, ExtractWeekDay, TruncDate
from .models import Product

LINE = F("price") * F("quantity")

def num(x):
    return float(x or 0)

def build(items, start, end, profit=False):
    """Chart-ready numbers (KES) from SaleItem rows between two dates."""
    start = max(start, end - timedelta(days=400))
    days = [start + timedelta(n) for n in range((end - start).days + 1)]
    money = {"sales": Sum(LINE), "n": Count("sale", distinct=True)}
    if profit:
        money["profit"] = Sum((F("price") - F("cost")) * F("quantity"))
    daily = {r["d"]: r for r in items.annotate(d=TruncDate("sale__created")).values("d").annotate(**money)}
    pick = lambda key: [num(daily[d][key]) if d in daily else 0 for d in days]
    out = {"daily": {"labels": [d.strftime("%d %b") for d in days], "sales": pick("sales"), "count": pick("n")}}
    if profit:
        out["daily"]["profit"] = pick("profit")

    def top(field, limit, key="sales"):
        rows = items.values(field).annotate(sales=Sum(LINE), bottles=Sum("quantity")).order_by("-" + key)[:limit]
        return {"labels": [r[field] or "Uncategorised" for r in rows], "values": [num(r[key]) for r in rows]}

    out["products"] = top("name", 8, "bottles")
    out["staff"] = top("sale__cashier__username", 8)
    out["categories"] = top("product__category", 8)
    out["methods"] = top("sale__method", 4)
    hours = {r["h"]: num(r["t"]) for r in items.annotate(h=ExtractHour("sale__created")).values("h").annotate(t=Sum(LINE))}
    out["hours"] = {"labels": [f"{h}:00" for h in range(24)], "values": [hours.get(h, 0) for h in range(24)]}
    week = {r["w"]: num(r["t"]) for r in items.annotate(w=ExtractWeekDay("sale__created")).values("w").annotate(t=Sum(LINE))}
    out["weekdays"] = {"labels": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], "values": [week.get(w, 0) for w in (2, 3, 4, 5, 6, 7, 1)]}
    return out

def stock(profit):
    """Stock by category: value at cost for people who may see costs, otherwise bottles."""
    rows = Product.objects.filter(active=True).values("category").annotate(b=Sum("quantity"), v=Sum(F("quantity") * F("buying_price")))
    key = "v" if profit else "b"
    return {"labels": [r["category"] or "Uncategorised" for r in rows], "values": [num(r[key]) for r in rows], "unit": "KES" if profit else "bottles"}