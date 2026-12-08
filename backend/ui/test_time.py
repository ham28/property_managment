import os
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings
from django.utils.timezone import localdate

from config.time import today


class TodayTests(SimpleTestCase):
    def test_debug_fake_date_and_production_date(self):
        with override_settings(DEBUG=True), patch.dict(os.environ, {"DJANGO_FAKE_TODAY": "2030-02-03"}):
            self.assertEqual(today().isoformat(), "2030-02-03")
        with override_settings(DEBUG=False), patch.dict(os.environ, {"DJANGO_FAKE_TODAY": "2030-02-03"}):
            self.assertEqual(today(), localdate())
