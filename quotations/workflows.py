"""Only staff workflow entry points may prepare or approve quotations."""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from core.business_rules import QUOTE_TRANSITIONS, require_permission, validate_approval, validate_transition, validate_version
from core.workflow_models import workflow_delete, workflow_save
from .models import Quote, QuoteLine, QuoteRevision


EDITABLE_FIELDS = {
    "customer", "service", "pickup_location", "destination", "transport_mode",
    "cargo_description", "weight", "cargo_value", "special_instructions",
    "trade_type", "base_amount", "rate_per_kg", "surcharge", "discount", "tax_rate", "valid_until",
}
LINE_FIELDS = {"description", "quantity", "unit", "unit_price", "position"}
LINE_EDITABLE_STATUSES = {"pending", "reviewed"}
CUSTOMER_DECISIONS = {"accepted", "declined"}


def apply_details(quote, data):
    if set(data) - EDITABLE_FIELDS:
        raise ValidationError("Unsupported quotation fields. Use the status workflow for approval.")
    for field, value in data.items():
        setattr(quote, field, value)


def apply_line_details(line, data):
    if set(data) - LINE_FIELDS:
        raise ValidationError("Unsupported line item fields.")
    for field, value in data.items():
        setattr(line, field, value)
    line.description = (line.description or "").strip()
    if not line.description:
        raise ValidationError("Describe the service or charge before saving the line.")


def require_editable_lines(quote):
    """Line items freeze with the commercial terms they belong to."""
    if quote.status not in LINE_EDITABLE_STATUSES:
        raise ValidationError("Reopen the quotation before changing its line items.")
    if hasattr(quote, "shipment") or hasattr(quote, "invoice") or hasattr(quote, "sales_order"):
        raise ValidationError("Converted quotations are locked.")


def refresh_totals(quote, actor, reason):
    """Recalculate the quotation from stored lines and record the change."""
    workflow_save(quote, actor, "line_items_updated", reason)


def clear_customer_decision(quote):
    """A revised offer must be presented again; old consent never carries over."""
    quote.customer_decision = ""
    quote.customer_decision_note = ""
    quote.customer_decided_at = None
    quote.customer_decided_by = None
    quote.customer_decision_revision = None


def create_revision(quote, actor, reason):
    """Freeze the approved terms so later edits cannot rewrite history."""
    highest = quote.revisions.aggregate(value=Max("number"))["value"] or 0
    return QuoteRevision.objects.create(
        quote=quote, number=highest + 1, reason=reason,
        currency=quote.currency, total_amount=quote.total_amount,
        snapshot=quote.snapshot(), created_by=actor,
    )


@transaction.atomic
def record_customer_decision(*, quote_id, customer_id, actor, decision, note="", expected_version=None):
    """Store the customer's answer to an approved, unexpired offer.

    Ownership is re-checked here so the service stays safe even if a caller
    forgets to scope the queryset to the logged-in customer.
    """
    quote = Quote.objects.select_for_update().get(pk=quote_id)
    if quote.customer_id != customer_id:
        raise ValidationError("This quotation belongs to another customer.")
    validate_version(quote, expected_version)
    if decision not in CUSTOMER_DECISIONS:
        raise ValidationError("Choose whether to accept or decline the quotation.")
    if quote.status != "approved":
        raise ValidationError("This quotation is not open for a customer decision.")
    if quote.valid_until and quote.valid_until < timezone.localdate():
        raise ValidationError("This quotation has expired. Ask NASIL for a revised offer.")
    if quote.customer_decision:
        raise ValidationError("A decision has already been recorded for this quotation.")
    note = note.strip()
    if decision == "declined" and not note:
        raise ValidationError("Tell us why you are declining so we can revise the offer.")
    quote.customer_decision = decision
    quote.customer_decision_note = note
    quote.customer_decided_at = timezone.now()
    quote.customer_decided_by = actor
    # Tie the answer to the exact revision shown; legacy quotes may predate revisions.
    quote.customer_decision_revision = quote.revisions.first()
    reason = f"Customer {decision}" + (f": {note}" if note else "")
    workflow_save(quote, actor, "customer_decision", reason)
    return quote


@transaction.atomic
def create_quote(*, actor, data):
    require_permission(actor, "quotations.add_quote")
    quote = Quote(created_by=actor, prepared_by=actor)
    apply_details(quote, data)
    workflow_save(quote, actor, "created")
    return quote


@transaction.atomic
def update_quote(*, quote_id, actor, data, expected_version=None):
    require_permission(actor, "quotations.change_quote")
    quote = Quote.objects.select_for_update().get(pk=quote_id)
    validate_version(quote, expected_version)
    if quote.status == "approved" or hasattr(quote, "shipment") or hasattr(quote, "invoice") or hasattr(quote, "sales_order"):
        raise ValidationError("Reopen the quotation before editing. Converted quotations are locked.")
    apply_details(quote, data)
    quote.prepared_by = actor
    workflow_save(quote, actor, "updated")
    return quote


@transaction.atomic
def save_quote_line(*, actor, quote_id, data, line_id=None, expected_version=None):
    """Add or update one service line, then reprice the quotation."""
    require_permission(actor, "quotations.change_quote")
    quote = Quote.objects.select_for_update().get(pk=quote_id)
    validate_version(quote, expected_version)
    require_editable_lines(quote)
    line = QuoteLine.objects.select_for_update().get(pk=line_id, quote=quote) if line_id else QuoteLine(quote=quote)
    apply_line_details(line, data)
    if line_id is None and "position" not in data:
        line.position = quote.lines.count()
    workflow_save(line, actor, "quote_line_saved")
    refresh_totals(quote, actor, f"Line: {line.description} — {line.quantity} x {line.unit_price}")
    return quote


@transaction.atomic
def remove_quote_line(*, actor, quote_id, line_id, expected_version=None):
    """Delete one service line and reprice the quotation."""
    require_permission(actor, "quotations.change_quote")
    quote = Quote.objects.select_for_update().get(pk=quote_id)
    validate_version(quote, expected_version)
    require_editable_lines(quote)
    line = QuoteLine.objects.select_for_update().filter(pk=line_id, quote=quote).first()
    if not line:
        raise ValidationError("That line no longer exists. Reload the quotation.")
    description = line.description
    workflow_delete(line)
    refresh_totals(quote, actor, f"Removed line: {description}")
    return quote


@transaction.atomic
def transition_quote(*, quote_id, actor, target, reason="", expected_version=None):
    require_permission(actor, "quotations.approve_quote" if target == "approved" else "quotations.change_quote")
    quote = Quote.objects.select_for_update().get(pk=quote_id)
    validate_version(quote, expected_version)
    validate_transition(quote.status, target, QUOTE_TRANSITIONS)
    if quote.status == target:
        return quote
    if hasattr(quote, "shipment") or hasattr(quote, "invoice") or hasattr(quote, "sales_order"):
        raise ValidationError("A converted quotation cannot change status.")
    reason = reason.strip()
    if (target == "rejected" or quote.status == "approved") and not reason:
        raise ValidationError("A reason is required to reject or reopen a quotation.")
    if target == "approved":
        quote.clean()
        validate_approval(quote, actor)
        quote.approved_by, quote.approved_at = actor, timezone.now()
    else:
        quote.approved_by, quote.approved_at = None, None
        # Reopening or rejecting an offer invalidates any prior customer answer.
        clear_customer_decision(quote)
    quote.status = target
    workflow_save(quote, actor, "status_changed", reason)
    if target == "approved":
        create_revision(quote, actor, reason or "Approved quotation")
    return quote
