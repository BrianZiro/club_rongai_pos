from django import forms
from .models import Product

class ProductForm(forms.ModelForm):
    opening_stock = forms.IntegerField(min_value=0, label="Quantity in stock")

    class Meta:
        model = Product
        fields = ["name", "brand", "barcode", "description", "category", "bottle_size", "sku", "buying_price", "selling_price", "reorder_level", "active"]

    def __init__(self, *args, can_price=True, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            del self.fields["opening_stock"]
            if not can_price:
                for f in ("buying_price", "selling_price"):
                    self.fields[f].disabled = True

    def clean_barcode(self):
        return self.cleaned_data["barcode"] or None

    def clean_sku(self):
        return self.cleaned_data["sku"] or None

class StockForm(forms.Form):
    kind = forms.ChoiceField(label="Type", choices=[("addition", "Addition"), ("return", "Return"), ("damaged", "Damaged"),
                                                    ("deduction", "Deduction"), ("adjustment", "Adjustment (+ or -)")])
    change = forms.IntegerField(label="Bottles")
    reason = forms.CharField(max_length=200)
