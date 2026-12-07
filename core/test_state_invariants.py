"""Terminal business states carry their own evidence.

Workflow services always write status, timestamp and reason together. These
tests prove the schema refuses hand-built or legacy rows that would otherwise
leave a status claiming something the record cannot substantiate.
"""
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone

from core.test_commercial_fixtures import CommercialFixtureMixin
from finance.services import import_statement, record_payment
from payments.services import issue_invoice


class StateInvariantTests(CommercialFixtureMixin, TestCase):
    def make_invoice(self):
        return issue_invoice(
            actor=self.maker,
            quote_id=self.quote.pk,
            due_date=timezone.localdate() + timedelta(days=30),
        )

    def test_quote_decision_requires_who_and_when(self):
        self.quote.customer_decision = "accepted"
        with self.assertRaisesMessage(ValidationError, "quote_customer_decision_consistency"):
            self.quote.full_clean()

        self.quote.customer_decided_at = timezone.now()
        self.quote.customer_decided_by = self.maker
        self.quote.full_clean()  # The revision link stays optional for legacy quotes.

    def test_quote_decision_cleared_leaves_no_attribution(self):
        self.quote.customer_decided_at = timezone.now()
        self.quote.customer_decided_by = self.maker
        with self.assertRaisesMessage(ValidationError, "quote_customer_decision_consistency"):
            self.quote.full_clean()

    def test_invoice_void_requires_reason_and_timestamp(self):
        invoice = self.make_invoice()
        invoice.status = "void"
        with self.assertRaisesMessage(ValidationError, "invoice_void_consistency"):
            invoice.full_clean()

        invoice.voided_at = timezone.now()
        invoice.void_reason = "Duplicate invoice"
        invoice.full_clean()

    def test_issued_invoice_cannot_carry_void_evidence(self):
        invoice = self.make_invoice()
        invoice.voided_at = timezone.now()
        with self.assertRaisesMessage(ValidationError, "invoice_void_consistency"):
            invoice.full_clean()

    def test_payment_reversal_requires_reason_and_timestamp(self):
        invoice = self.make_invoice()
        payment = record_payment(
            actor=self.maker, invoice=invoice, amount=invoice.amount,
            currency=invoice.currency, method="bank",
            external_reference="PAY-INVARIANT", idempotency_key="invariant-key",
        )
        payment.status = "reversed"
        with self.assertRaisesMessage(ValidationError, "payment_reversal_consistency"):
            payment.full_clean()

        payment.reversed_at = timezone.now()
        payment.reversal_reason = "Duplicate receipt"
        payment.full_clean()

    def test_posted_payment_cannot_carry_reversal_evidence(self):
        invoice = self.make_invoice()
        payment = record_payment(
            actor=self.maker, invoice=invoice, amount=invoice.amount,
            currency=invoice.currency, method="bank",
            external_reference="PAY-POSTED", idempotency_key="posted-key",
        )
        payment.reversal_reason = "Not actually reversed"
        with self.assertRaisesMessage(ValidationError, "payment_reversal_consistency"):
            payment.full_clean()

    def test_reconciliation_close_requires_timestamp(self):
        reconciliation = import_statement(
            actor=self.maker, number="REC-INVARIANT", currency="UGX",
            statement_date=timezone.localdate(), opening_balance="0", closing_balance="10",
            csv_file=SimpleUploadedFile(
                "statement.csv",
                b"external_reference,amount,posted_date,description\nREF-1,10,2026-01-01,Receipt\n",
                content_type="text/csv",
            ),
        )
        reconciliation.status = "closed"
        with self.assertRaisesMessage(ValidationError, "reconciliation_close_consistency"):
            reconciliation.full_clean()

        reconciliation.closed_at = timezone.now()
        reconciliation.full_clean()
