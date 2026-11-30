from django.utils.timezone import localtime


MONTHS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre",
          "octobre", "novembre", "décembre")


def mois_fr(month):
    return MONTHS[month - 1]


def mois_annee(period):
    year, month = period.split("-")
    return f"{mois_fr(int(month)).capitalize()} {year}"


def montant(n):
    return f"{n:,}".replace(",", " ") + " Ar"


def date_fr(d):
    return f"{d.day:02d}/{d.month:02d}/{d.year:04d}"


def datetime_fr(dt):
    local = localtime(dt)
    return f"{date_fr(local)} à {local:%H:%M}"
