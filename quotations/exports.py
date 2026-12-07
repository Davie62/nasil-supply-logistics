"""Customer-facing quotation PDF built from the stored commercial totals."""
from decimal import Decimal, ROUND_HALF_UP

from django.utils import timezone

from operations.exports import export_pdf


def quotation_rows(quote):
    """One displayed row per priced component; amounts come from the record."""
    freight = (quote.base_amount + quote.weight * quote.rate_per_kg).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    rows = [(
        f"Freight - {quote.pickup_location} to {quote.destination}",
        f"{quote.weight} kg at {quote.rate_per_kg} per kg",
        f"{quote.currency} {freight}",
    )]
    rows.extend(
        (
            line.description,
            f"{line.quantity} {line.unit or 'unit'} at {line.unit_price}",
            f"{quote.currency} {line.line_total}",
        )
        for line in quote.lines.all()
    )
    if quote.surcharge:
        rows.append(("Surcharge", "Additional handling", f"{quote.currency} {quote.surcharge}"))
    if quote.discount:
        rows.append(("Discount", "Negotiated reduction", f"- {quote.currency} {quote.discount}"))
    return rows


def quotation_pdf_response(quote, reference):
    from organization.services import document_identity
    status = quote.get_status_display()
    if quote.valid_until and quote.valid_until < timezone.localdate():
        status += " (expired)"
    # The document the customer holds must identify the approved revision.
    revision = quote.revisions.first() if quote.status == "approved" else None
    metadata = [
        ("Customer", quote.customer.full_name),
        ("Status", status),
        ("Cargo", quote.cargo_description),
        ("Trade scope", quote.get_trade_type_display()),
        ("Subtotal", f"{quote.currency} {quote.subtotal}"),
        ("Tax", f"{quote.tax_rate}% - {quote.currency} {quote.tax_amount}"),
        ("Total", f"{quote.currency} {quote.total_amount}"),
        ("Valid until", quote.valid_until or "Not set"),
        ("Prepared by", quote.prepared_by or "NASIL team"),
    ]
    if revision:
        metadata.insert(1, ("Revision", f"#{revision.number}"))
    return export_pdf(
        title=f"Quotation {quote.quote_number}",
        columns=["Item", "Basis", "Amount"],
        rows=quotation_rows(quote),
        reference=reference,
        portrait=True,
        metadata=metadata,
        seller=document_identity(),
    )
