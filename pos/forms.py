from django import forms
import re
from .models import PaymentChannel, Product

class ProductForm(forms.ModelForm):
    opening_stock = forms.IntegerField(min_value=0, label="Quantity in stock")

    class Meta:
        model = Product
        fields = ["name", "brand", "barcode", "description", "category", "bottle_size", "sku", "buying_price", "selling_price", "reorder_level", "active"]

    def __init__(self, *args, can_price=True, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "form-check-input" if isinstance(field.widget, forms.CheckboxInput) else "form-control")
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

class PaymentChannelForm(forms.ModelForm):
    EQUITY_BUSINESS_NUMBER = "247247"
    class Meta:
        model = PaymentChannel
        fields = ["name", "kind", "provider", "destination", "account_number", "active", "description", "integration"]
        widgets = {"description": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if isinstance(field.widget, forms.CheckboxInput):
                field.widget.attrs["class"] = "form-check-input"
            else:
                field.widget.attrs["class"] = "form-select" if isinstance(field.widget, forms.Select) else "form-control"
                field.widget.attrs.setdefault("placeholder", field.label)

    def clean_integration(self):
        value = self.cleaned_data["integration"].strip().lower()
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", value):
            raise forms.ValidationError("Use a simple profile key such as default or rongai_till.")
        return value

    def clean(self):
        data = super().clean()
        if data.get("provider") == "equity":
            data["kind"] = "paybill"
            data["destination"] = self.EQUITY_BUSINESS_NUMBER
            data["integration"] = "manual"
            if not data.get("account_number"):
                self.add_error("account_number", "Enter the Equity account number.")
        elif data.get("provider") == "safaricom" and data.get("kind") not in ("till", "paybill"):
            self.add_error("kind", "Safaricom channels must be a Till or PayBill.")
        return data
