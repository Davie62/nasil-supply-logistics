"""Audited edits of the single legal company and document identity lookups."""
from django.core.exceptions import ValidationError
from django.db import transaction

from core.business_rules import require_permission
from operations.commercial import editable_data
from operations.services import event, managed_save

from .models import Company

COMPANY_FIELDS = (
    "name", "registration_number", "tin", "email", "phone", "website",
    "address", "logo", "is_active",
)


@transaction.atomic
def save_company(*, actor, data, record_id=None, expected_version=None):
    require_permission(actor, "organization.change_company" if record_id else "organization.add_company")
    editable_data(data, COMPANY_FIELDS)
    company = Company.all_objects.select_for_update().get(pk=record_id) if record_id else Company(created_by=actor)
    # Company has no numeric version, so its update timestamp is the optimistic token.
    if record_id and expected_version is not None and str(company.updated_at) != str(expected_version):
        raise ValidationError("Company profile changed. Reload before saving.")
    before = {field: str(getattr(company, field)) for field in COMPANY_FIELDS} if record_id else {}
    for key, value in data.items():
        setattr(company, key, value)
    company.updated_by = actor
    company.full_clean()
    managed_save(company)
    event(actor, "company", company.pk, "company_saved",
          before=before, after={field: str(getattr(company, field)) for field in COMPANY_FIELDS})
    return company


def document_identity():
    """Seller details printed on commercial documents; ``None`` keeps the static fallback."""
    company = Company.objects.order_by("created_at", "pk").first()
    if company is None:
        return None
    return {
        "name": company.name,
        "tin": company.tin,
        "registration_number": company.registration_number,
        "address": company.address,
        "phone": company.phone,
        "email": company.email,
    }
