"""Year-scoped, gap-free invoice numbering."""
from datetime import date

from django.db import transaction
from django.test import TestCase
from django.utils import timezone

from core.test_commercial_fixtures import CommercialFixtureMixin
from payments.models import Invoice, InvoiceNumberSequence
from payments.services import issue_invoice, next_invoice_number, void_invoice


class InvoiceNumberingTests(CommercialFixtureMixin, TestCase):
    def test_numbers_are_sequential_within_the_year(self):
        year = timezone.localdate().year
        self.assertEqual(next_invoice_number(), f"INV-{year}-0001")
        self.assertEqual(next_invoice_number(), f"INV-{year}-0002")

    def test_each_calendar_year_starts_a_new_series(self):
        self.assertEqual(next_invoice_number(today=date(2030, 1, 1)), "INV-2030-0001")
        self.assertEqual(next_invoice_number(today=date(2030, 12, 31)), "INV-2030-0002")
        self.assertEqual(next_invoice_number(today=date(2031, 1, 1)), "INV-2031-0001")

    def test_rolled_back_allocation_does_not_create_a_gap(self):
        class Abort(Exception):
            pass

        expected = f"INV-{timezone.localdate().year}-0001"
        with self.assertRaises(Abort):
            with transaction.atomic():
                self.assertEqual(next_invoice_number(), expected)
                raise Abort
        self.assertEqual(next_invoice_number(), expected)

    def test_issued_invoice_uses_the_series_and_void_keeps_its_number(self):
        year = timezone.localdate().year
        invoice = issue_invoice(actor=self.approver, quote_id=self.quote.pk, due_date=timezone.localdate())
        self.assertEqual(invoice.number, f"INV-{year}-0001")

        void_invoice(actor=self.approver, invoice_id=invoice.pk, reason="Numbering regression test")
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, "void")
        self.assertEqual(invoice.number, f"INV-{year}-0001")
        self.assertEqual(InvoiceNumberSequence.objects.get(year=year).last_number, 1)
