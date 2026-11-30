from datetime import UTC, date, datetime, timedelta, timezone

from django.test import SimpleTestCase
from django.utils.timezone import override

from .format import date_fr, datetime_fr, montant


class FormatTests(SimpleTestCase):
    def test_amounts(self):
        self.assertEqual(montant(650000), "650 000 Ar")
        self.assertEqual(montant(-1234567), "-1 234 567 Ar")
        self.assertEqual(montant(0), "0 Ar")

    def test_dates_and_local_time(self):
        self.assertEqual(date_fr(date(2026, 11, 30)), "30/11/2026")
        with override(timezone(timedelta(hours=3))):
            self.assertEqual(datetime_fr(datetime(2026, 11, 29, 22, 42, tzinfo=UTC)), "30/11/2026 à 01:42")
