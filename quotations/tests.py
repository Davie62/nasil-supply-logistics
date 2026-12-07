from datetime import timedelta
from decimal import Decimal
from io import BytesIO

from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from pypdf import PdfReader

from accounts.models import User
from customers.models import Customer
from operations.models import OperationsEvent
from shipments.workflows import convert_quote_to_shipment
from .models import Quote, QuoteLine, QuoteRevision
from .workflows import (
    create_quote, record_customer_decision, remove_quote_line, save_quote_line,
    transition_quote, update_quote,
)


class QuotationWorkflowTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="quote-user", password="Strong-password-123", is_staff=True)
        self.customer = Customer.objects.create(full_name="Quote Customer", email="quote@example.com", phone="+256700000002")
        self.user.user_permissions.add(*Permission.objects.filter(content_type__app_label="quotations", content_type__model="quote"))
        self.client.force_login(self.user)

    def test_create_and_update_quotation(self):
        response = self.client.post(reverse("quotation_create"), {
            "customer": self.customer.pk, "service": "", "pickup_location": "Kampala",
            "destination": "Mbarara", "transport_mode": "Road", "cargo_description": "Food",
            "weight": "100.00", "cargo_value": "500000", "special_instructions": "", "status": "pending",
        })
        self.assertRedirects(response, reverse("quotation_list"))
        quote = Quote.objects.get(customer=self.customer)
        response = self.client.post(reverse("quotation_update", args=[quote.pk]), {
            "record_version": quote.version,
            "customer": self.customer.pk, "service": "", "pickup_location": quote.pickup_location,
            "destination": quote.destination, "transport_mode": "Road", "cargo_description": "Food",
            "weight": "100.00", "cargo_value": "500000", "special_instructions": "", "status": "approved",
        })
        self.assertRedirects(response, reverse("quotation_list"))
        quote.refresh_from_db()
        # Posting an approval through the details form must not approve it.
        self.assertEqual(quote.status, "pending")

    # Create your tests here.

# Create your tests here.


@override_settings(QUOTATION_APPROVAL_THRESHOLDS={"UGX": "1000000", "USD": "1000"})
class QuoteLineWorkflowTests(TestCase):
    """Service lines are priced with the quotation and frozen with its terms."""

    def setUp(self):
        self.maker = User.objects.create_user(
            username="line-maker", password="Strong-password-123", is_staff=True
        )
        self.maker.user_permissions.add(
            *Permission.objects.filter(content_type__app_label="quotations")
        )
        self.approver = User.objects.create_user(
            username="line-approver", email="line-approver@example.com",
            password="Strong-password-123", is_staff=True, is_superuser=True,
        )
        self.customer = Customer.objects.create(
            full_name="Line Customer", email="lines@example.com", phone="+256700000003"
        )
        self.quote = create_quote(actor=self.maker, data={
            "customer": self.customer, "pickup_location": "Kampala",
            "destination": "Gulu", "cargo_description": "Packaged goods",
            "weight": 10, "base_amount": 100, "rate_per_kg": 2,
            "valid_until": timezone.localdate() + timedelta(days=30),
        })

    def add_line(self, **overrides):
        data = {"description": "Loading", "quantity": 3, "unit": "hours", "unit_price": 50}
        data.update(overrides)
        return save_quote_line(
            actor=self.maker, quote_id=self.quote.pk,
            data=data, expected_version=self.quote.version,
        )

    def test_line_is_added_to_quotation_totals(self):
        self.add_line()
        self.quote.refresh_from_db()
        self.assertEqual(self.quote.lines.get().line_total, Decimal("150.00"))
        self.assertEqual(self.quote.subtotal, Decimal("270.00"))
        self.assertEqual(self.quote.total_amount, Decimal("270.00"))
        self.assertEqual(self.quote.version, 2)
        self.assertEqual(self.quote.audit_records.order_by("-pk").first().action, "line_items_updated")

    def test_line_total_is_rounded_to_cents(self):
        self.add_line(quantity="0.333", unit_price="10.00")
        self.assertEqual(self.quote.lines.get().line_total, Decimal("3.33"))
        self.quote.refresh_from_db()
        self.assertEqual(self.quote.subtotal, Decimal("123.33"))

    def test_line_is_locked_once_approved(self):
        transition_quote(quote_id=self.quote.pk, actor=self.maker, target="reviewed")
        transition_quote(quote_id=self.quote.pk, actor=self.approver, target="approved")
        with self.assertRaises(ValidationError):
            self.add_line()
        self.assertFalse(QuoteLine.objects.filter(quote=self.quote).exists())

    def test_direct_line_write_is_blocked(self):
        line = QuoteLine(quote=self.quote, description="Bypass", quantity=1, unit_price=5)
        with self.assertRaises(ValidationError):
            line.save()

    def test_removing_a_line_reprices_the_quotation(self):
        quote = self.add_line()
        line = quote.lines.get()
        remove_quote_line(
            actor=self.maker, quote_id=self.quote.pk,
            line_id=line.pk, expected_version=quote.version,
        )
        self.quote.refresh_from_db()
        self.assertEqual(self.quote.subtotal, Decimal("120.00"))
        self.assertFalse(QuoteLine.objects.filter(quote=self.quote).exists())

    def test_lines_cannot_hide_an_excess_discount(self):
        self.add_line()
        with self.assertRaises(ValidationError):
            update_quote(quote_id=self.quote.pk, actor=self.maker, data={"discount": 500})

    def test_staff_adds_line_through_the_edit_screen(self):
        self.client.force_login(self.maker)
        response = self.client.post(reverse("quotation_update", args=[self.quote.pk]), {
            "line_action": "add", "record_version": self.quote.version,
            "description": "Packaging", "quantity": "2", "unit": "units", "unit_price": "25.00",
        })
        self.assertRedirects(response, reverse("quotation_update", args=[self.quote.pk]))
        self.quote.refresh_from_db()
        self.assertEqual(self.quote.total_amount, Decimal("170.00"))

    def test_staff_quotation_pdf_lists_lines_and_is_audited(self):
        self.add_line()
        self.client.force_login(self.maker)
        response = self.client.get(reverse("quotation_pdf", args=[self.quote.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        text = "\n".join(page.extract_text() for page in PdfReader(BytesIO(response.content)).pages)
        self.assertIn("Loading", text)
        self.assertIn("270.00", text)
        self.assertTrue(OperationsEvent.objects.filter(
            entity_type="quote", action="quotation_downloaded", entity_id=str(self.quote.pk)
        ).exists())


@override_settings(QUOTATION_APPROVAL_THRESHOLDS={"UGX": "1000000", "USD": "1000"})
class CustomerDecisionWorkflowTests(TestCase):
    """Customers answer an approved, unexpired offer exactly once."""

    def setUp(self):
        self.maker = User.objects.create_user(
            username="decision-maker", email="decision-maker@example.com",
            password="Strong-password-123", is_staff=True
        )
        self.maker.user_permissions.add(
            *Permission.objects.filter(content_type__app_label="quotations")
        )
        self.approver = User.objects.create_user(
            username="decision-approver", email="decision-approver@example.com",
            password="Strong-password-123", is_staff=True, is_superuser=True,
        )
        self.customer = Customer.objects.create(
            full_name="Decision Customer", email="decision@example.com", phone="+256700000004"
        )
        self.customer_user = User.objects.create_user(
            username="decision-customer", email="decision-customer@example.com",
            password="Strong-password-123",
        )
        self.quote = create_quote(actor=self.maker, data={
            "customer": self.customer, "pickup_location": "Kampala",
            "destination": "Mbale", "cargo_description": "Cement",
            "weight": 10, "base_amount": 100, "rate_per_kg": 2,
            "valid_until": timezone.localdate() + timedelta(days=30),
        })
        transition_quote(quote_id=self.quote.pk, actor=self.maker, target="reviewed")
        transition_quote(quote_id=self.quote.pk, actor=self.approver, target="approved")
        self.quote.refresh_from_db()

    def decide(self, decision="accepted", note="", customer_id=None):
        return record_customer_decision(
            quote_id=self.quote.pk, customer_id=customer_id or self.customer.pk,
            actor=self.customer_user, decision=decision, note=note,
            expected_version=self.quote.version,
        )

    def test_acceptance_is_recorded_and_audited(self):
        self.decide()
        self.quote.refresh_from_db()
        self.assertEqual(self.quote.customer_decision, "accepted")
        self.assertEqual(self.quote.customer_decided_by, self.customer_user)
        self.assertIsNotNone(self.quote.customer_decided_at)
        self.assertEqual(self.quote.customer_decision_revision.number, 1)
        audit = self.quote.audit_records.order_by("-pk").first()
        self.assertEqual(audit.action, "customer_decision")
        self.assertEqual(audit.actor, self.customer_user)

    def test_decision_points_at_the_revision_the_customer_answered(self):
        self.decide()
        transition_quote(
            quote_id=self.quote.pk, actor=self.approver, target="reviewed",
            reason="Customer asked for a revised rate",
        )
        self.quote.refresh_from_db()
        update_quote(
            quote_id=self.quote.pk, actor=self.maker, data={"base_amount": 150},
            expected_version=self.quote.version,
        )
        self.quote.refresh_from_db()
        transition_quote(quote_id=self.quote.pk, actor=self.approver, target="approved")
        self.quote.refresh_from_db()
        self.decide()
        self.quote.refresh_from_db()
        self.assertEqual(self.quote.customer_decision_revision.number, 2)
        self.assertEqual(self.quote.customer_decision_revision.total_amount, Decimal("170.00"))

    def test_declining_requires_a_note(self):
        with self.assertRaisesMessage(ValidationError, "why you are declining"):
            self.decide(decision="declined")
        self.quote.refresh_from_db()
        self.assertEqual(self.quote.customer_decision, "")

    def test_declined_quotation_cannot_be_converted(self):
        self.decide(decision="declined", note="Price too high")
        with self.assertRaisesMessage(ValidationError, "declined this quotation"):
            convert_quote_to_shipment(quote_id=self.quote.pk, actor=self.approver)

    def test_accepted_quotation_can_be_converted(self):
        self.decide()
        shipment = convert_quote_to_shipment(quote_id=self.quote.pk, actor=self.approver)
        self.assertEqual(shipment.quote_id, self.quote.pk)

    def test_expired_quotation_cannot_be_answered(self):
        type(self.quote)._base_manager.filter(pk=self.quote.pk).update(
            valid_until=timezone.localdate() - timedelta(days=1)
        )
        self.quote.refresh_from_db()
        with self.assertRaisesMessage(ValidationError, "expired"):
            self.decide()

    def test_only_approved_quotations_accept_a_decision(self):
        self.quote = create_quote(actor=self.maker, data={
            "customer": self.customer, "pickup_location": "Kampala",
            "destination": "Mbale", "cargo_description": "Cement",
            "weight": 10, "base_amount": 100, "rate_per_kg": 2,
            "valid_until": timezone.localdate() + timedelta(days=30),
        })
        with self.assertRaisesMessage(ValidationError, "not open"):
            self.decide()

    def test_another_customer_cannot_answer_the_offer(self):
        other = Customer.objects.create(
            full_name="Other Customer", email="other-decision@example.com", phone="+256700000005"
        )
        with self.assertRaisesMessage(ValidationError, "another customer"):
            self.decide(customer_id=other.pk)

    def test_a_second_decision_is_rejected(self):
        self.decide()
        self.quote.refresh_from_db()
        with self.assertRaisesMessage(ValidationError, "already been recorded"):
            self.decide(decision="declined", note="Changed my mind")

    def test_reopening_clears_the_customer_decision(self):
        self.decide()
        transition_quote(
            quote_id=self.quote.pk, actor=self.approver, target="reviewed",
            reason="Customer asked for a revised route",
        )
        self.quote.refresh_from_db()
        self.assertEqual(self.quote.customer_decision, "")
        self.assertIsNone(self.quote.customer_decided_at)
        self.assertIsNone(self.quote.customer_decision_revision)


@override_settings(QUOTATION_APPROVAL_THRESHOLDS={"UGX": "1000000", "USD": "1000"})
class QuoteRevisionWorkflowTests(TestCase):
    """Every approval preserves the exact terms the customer was shown."""

    def setUp(self):
        self.maker = User.objects.create_user(
            username="revision-maker", email="revision-maker@example.com",
            password="Strong-password-123", is_staff=True,
        )
        self.maker.user_permissions.add(
            *Permission.objects.filter(content_type__app_label="quotations")
        )
        self.approver = User.objects.create_user(
            username="revision-approver", email="revision-approver@example.com",
            password="Strong-password-123", is_staff=True, is_superuser=True,
        )
        self.customer = Customer.objects.create(
            full_name="Revision Customer", email="revision@example.com", phone="+256700000006"
        )
        self.quote = create_quote(actor=self.maker, data={
            "customer": self.customer, "pickup_location": "Kampala",
            "destination": "Arua", "cargo_description": "Steel",
            "weight": 10, "base_amount": 100, "rate_per_kg": 2,
            "valid_until": timezone.localdate() + timedelta(days=30),
        })

    def approve(self):
        transition_quote(quote_id=self.quote.pk, actor=self.maker, target="reviewed")
        transition_quote(quote_id=self.quote.pk, actor=self.approver, target="approved")
        self.quote.refresh_from_db()

    def test_approval_freezes_a_revision_with_lines(self):
        save_quote_line(
            actor=self.maker, quote_id=self.quote.pk, expected_version=self.quote.version,
            data={"description": "Loading", "quantity": 2, "unit": "hours", "unit_price": 25},
        )
        self.quote.refresh_from_db()
        self.approve()
        revision = self.quote.revisions.get()
        self.assertEqual(revision.number, 1)
        self.assertEqual(revision.total_amount, Decimal("170.00"))
        self.assertEqual(revision.snapshot["total_amount"], "170.00")
        self.assertEqual(revision.snapshot["lines"][0]["description"], "Loading")
        self.assertEqual(revision.created_by, self.approver)

    def test_reapproval_after_reopen_keeps_prior_terms(self):
        self.approve()
        transition_quote(
            quote_id=self.quote.pk, actor=self.approver, target="reviewed",
            reason="Customer requested a revised rate",
        )
        self.quote.refresh_from_db()
        update_quote(
            quote_id=self.quote.pk, actor=self.maker,
            data={"base_amount": 200}, expected_version=self.quote.version,
        )
        self.quote.refresh_from_db()
        self.approve()
        revisions = list(self.quote.revisions.order_by("number"))
        self.assertEqual([revision.number for revision in revisions], [1, 2])
        self.assertEqual(revisions[0].total_amount, Decimal("120.00"))
        self.assertEqual(revisions[1].total_amount, Decimal("220.00"))

    def test_revision_history_is_immutable(self):
        self.approve()
        revision = self.quote.revisions.get()
        revision.total_amount = Decimal("1.00")
        with self.assertRaises(ValidationError):
            revision.save()
        with self.assertRaises(ValidationError):
            revision.delete()
        with self.assertRaises(ValidationError):
            QuoteRevision.objects.filter(pk=revision.pk).update(total_amount=1)
        with self.assertRaises(ValidationError):
            QuoteRevision.objects.filter(pk=revision.pk).delete()

    def test_direct_line_delete_is_blocked(self):
        quote = save_quote_line(
            actor=self.maker, quote_id=self.quote.pk, expected_version=self.quote.version,
            data={"description": "Packaging", "quantity": 1, "unit_price": 10},
        )
        line = quote.lines.get()
        with self.assertRaises(ValidationError):
            line.delete()
        self.assertTrue(QuoteLine.objects.filter(pk=line.pk).exists())
