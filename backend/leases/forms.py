from django import forms
from django.core.exceptions import ValidationError
from ui.inputs import RENT, MoneyField

from .access import eligible_tenants
from .models import Lease
from .snapshot import clause_lines


class ClauseListField(forms.Field):
    def to_python(self, value):
        if value is None:
            return []
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            raise ValidationError("Saisissez une liste de clauses.")
        return clause_lines("\n".join(value))


class LeaseForm(forms.ModelForm):
    rent_amount = MoneyField(RENT, min_value=1)
    deposit_amount = MoneyField(min_value=0)
    clauses = ClauseListField(required=False)
    duration = forms.ChoiceField(choices=(("fixed", "Date de fin précise"), ("open", "Durée indéterminée")),
                                required=False)

    class Meta:
        model = Lease
        fields = ("tenant", "start_date", "end_date", "rent_amount", "deposit_amount", "due_day", "terms_text",
                  "notice_months", "end_conditions")

    def __init__(self, data, *, instance):
        super().__init__(data, instance=instance)
        self.fields.pop("terms_text")
        self.fields["tenant"].queryset = eligible_tenants(instance.property)
        self.fields["notice_months"].required = False

    def clean(self):
        data = super().clean()
        if "clauses" in data:
            clauses = data.pop("clauses")
            legacy = self.data.get("terms_text", "")
            if "clauses" not in self.data and isinstance(legacy, str):
                clauses = clause_lines(legacy)
            data["terms_text"] = "\n".join(clauses)
        start, end = data.get("start_date"), data.get("end_date")
        duration = data.pop("duration", "")
        if duration == "open":
            data["end_date"] = None
            data["notice_months"] = data.get("notice_months") or 1
        else:
            if not end and "end_date" not in self.errors:
                self.add_error("end_date", "Indiquez la date de fin du contrat.")
            elif start and end and end <= start:
                self.add_error("end_date", "La date de fin doit suivre la date de début.")
            data.update(notice_months=1, end_conditions="")
        return data


class SignatureForm(forms.Form):
    signature = forms.ImageField()

    def clean_signature(self):
        image = self.cleaned_data["signature"]
        if image.image.format != "PNG" or image.size > 2 * 1024 * 1024:
            raise ValidationError("La signature doit être une image PNG de 2 Mio maximum.")
        return image
