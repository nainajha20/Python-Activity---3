from decimal import Decimal
from django import forms
from django.core.validators import RegexValidator
from .models import Category, CompetitorPrice, Payment, Product, Review


class ProductFilterForm(forms.Form):
    q = forms.CharField(required=False, max_length=100, label="Search")
    category = forms.ModelChoiceField(queryset=Category.objects.none(), required=False, empty_label="All categories")
    code = forms.CharField(
        required=False,
        max_length=20,
        label="Product code",
        validators=[RegexValidator(r"^[A-Z0-9][A-Z0-9-]{3,19}$", "Enter a valid product code (4–20 uppercase letters, numbers or hyphens).")],
    )
    min_price = forms.DecimalField(required=False, min_value=Decimal("0"), max_digits=10, decimal_places=2)
    max_price = forms.DecimalField(required=False, min_value=Decimal("0"), max_digits=10, decimal_places=2)
    sort = forms.ChoiceField(
        required=False,
        choices=[("featured", "Recommended"), ("price_asc", "Price: low to high"), ("price_desc", "Price: high to low"), ("name", "Name: A to Z")],
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = Category.objects.all()

    def clean_code(self):
        return self.cleaned_data.get("code", "").strip().upper()


class CheckoutForm(forms.Form):
    full_name = forms.CharField(max_length=120, label="Full name")
    email = forms.EmailField(max_length=254)
    phone = forms.CharField(
        max_length=10,
        validators=[RegexValidator(r"^[6-9][0-9]{9}$", "Enter a valid 10-digit Indian mobile number.")],
        help_text="10 digits, starting from 6, 7, 8 or 9.",
    )
    address = forms.CharField(widget=forms.Textarea(attrs={"rows": 3}), max_length=500)
    city = forms.CharField(max_length=80)
    pincode = forms.CharField(
        max_length=6,
        validators=[RegexValidator(r"^[1-9][0-9]{5}$", "Enter a valid 6-digit PIN code.")],
    )
    payment_method = forms.ChoiceField(
        choices=Payment.METHOD_CHOICES,
        widget=forms.RadioSelect,
        initial="COD",
        label="Payment method",
    )


class ReviewForm(forms.ModelForm):
    class Meta:
        model = Review
        fields = ["customer_name", "rating", "title", "body"]
        widgets = {
            "rating": forms.Select(choices=[(5, "5 · Excellent"), (4, "4 · Very good"), (3, "3 · Good"), (2, "2 · Fair"), (1, "1 · Poor")]),
            "body": forms.Textarea(attrs={"rows": 4}),
        }


class PriceLookupForm(forms.Form):
    product = forms.ModelChoiceField(queryset=Product.objects.none(), label="Match to VISTORA product")
    source_name = forms.CharField(max_length=100, label="Website / store name")
    page_url = forms.URLField(max_length=600, label="Public product page URL", help_text="Use a page you are permitted to access. Some stores block automated requests.")
    manual_price = forms.DecimalField(
        required=False,
        min_value=Decimal("0.01"),
        max_digits=10,
        decimal_places=2,
        label="Price (optional fallback, ₹)",
        help_text="Enter the displayed price here if the website blocks automatic extraction.",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = Product.objects.filter(active=True).order_by("name")


class ReportRangeForm(forms.Form):
    start = forms.DateField(required=False, label="From", widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}))
    end = forms.DateField(required=False, label="To", widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}))

    def clean(self):
        data = super().clean()
        start, end = data.get("start"), data.get("end")
        if start and end and start > end:
            raise forms.ValidationError("The \"From\" date must be on or before the \"To\" date.")
        return data
