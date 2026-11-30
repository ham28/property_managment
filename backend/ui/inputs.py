from django import forms


class MoneyField(forms.IntegerField):
    def to_python(self, value):
        if isinstance(value, str):
            value = "".join(value.split())
        return super().to_python(value)


def days():
    return [{"value": n, "label": f"Le {n}"} for n in range(1, 29)]
