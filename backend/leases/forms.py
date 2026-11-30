from django import forms
from django.core.exceptions import ValidationError
from ui.inputs import MoneyField

from .access import eligible_tenants
from .models import Lease


class LeaseForm(forms.ModelForm):
    rent_amount = MoneyField(min_value=0)
    deposit_amount = MoneyField(min_value=0)
    class Meta:
        model = Lease
        fields = ("tenant", "start_date", "end_date", "rent_amount", "deposit_amount", "due_day", "terms_text")

    def __init__(self, data, *, instance):
        super().__init__(data, instance=instance)
        self.fields["tenant"].queryset = eligible_tenants(instance.property)

    def clean(self):
        data = super().clean()
        start, end = data.get("start_date"), data.get("end_date")
        if start and end and end < start:
            self.add_error("end_date", "La date de fin ne peut pas précéder la date de début.")
        return data


class SignatureForm(forms.Form):
    signature = forms.ImageField()

    def clean_signature(self):
        image = self.cleaned_data["signature"]
        if image.image.format != "PNG" or image.size > 2 * 1024 * 1024:
            raise ValidationError("La signature doit être une image PNG de 2 Mio maximum.")
        return image
