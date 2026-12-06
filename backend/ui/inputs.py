import re

from django import forms


PHONE = {"pattern": r"(?:0[.-]?(?:[0-9][.-]?){8}[0-9]|\+261[.-]?(?:[0-9][.-]?){8}[0-9])",
         "pattern_message": "Numéro invalide. Exemple : 034 00 000 00.", "strip_spaces": True}
CIN_NUMBER = {"pattern": r"[0-9]{12}", "pattern_message": "Le numéro de CIN doit avoir 12 chiffres.",
              "strip_spaces": True}
NAME = {"pattern": r"[^\d\r\n]{2,}", "pattern_message": "Entrez un nom valide."}
PASSWORD = {"pattern": r"(?=[\s\S]*\S)[\s\S]{6,}", "pattern_message": "Au moins 6 caractères."}
RENT = {"pattern": r"0*[1-9][0-9]*", "pattern_message": "Saisissez un loyer entier supérieur à zéro.",
        "strip_spaces": True}
MONEY = {"pattern": r"[0-9]+", "pattern_message": "Saisissez un montant entier.", "strip_spaces": True}
SURFACE = {"pattern": r"0*[1-9][0-9]{0,3}", "pattern_message": "Saisissez une surface de 1 à 9999."}
ROOMS = {"pattern": r"0*[1-9][0-9]?", "pattern_message": "Saisissez un nombre de pièces de 1 à 99."}
REFERENCE = {"pattern": r"[\s\S]{0,60}", "pattern_message": "Saisissez au maximum 60 caractères."}


def normalize_phone(value):
    compact = re.sub(r"[\s.-]", "", value)
    return "0" + compact[4:] if compact.startswith("+261") else compact


def validate_input(value, rule):
    if rule.get("strip_spaces"):
        value = "".join(value.split())
    if not re.fullmatch(rule["pattern"], value):
        raise forms.ValidationError(rule["pattern_message"])
    return value


class PatternField(forms.CharField):
    def __init__(self, rule, *, normalize=None, **kwargs):
        super().__init__(**kwargs)
        self.rule = rule
        self.normalize = normalize

    def clean(self, value):
        value = super().clean(value)
        if not value and not self.required:
            return value
        value = validate_input(value, self.rule)
        return self.normalize(value) if self.normalize else value


class MoneyField(forms.IntegerField):
    def __init__(self, rule=MONEY, **kwargs):
        super().__init__(**kwargs)
        self.rule = rule

    def to_python(self, value):
        if value not in self.empty_values:
            value = validate_input(str(value).strip(), self.rule)
        return super().to_python(value)


def days():
    return [{"value": n, "label": f"Le {n}"} for n in range(1, 29)]
