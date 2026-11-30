from django.utils.timezone import localtime


def montant(n):
    return f"{n:,}".replace(",", " ") + " Ar"


def date_fr(d):
    return f"{d.day:02d}/{d.month:02d}/{d.year:04d}"


def datetime_fr(dt):
    local = localtime(dt)
    return f"{date_fr(local)} à {local:%H:%M}"
