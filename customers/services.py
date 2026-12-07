"""Staff edits of customer contact data are audited like other business records.

Customers are referenced by quotations, shipments and portal access, so a
change of contact details must be attributable even though the model itself is
not a commercial workflow record.
"""
from django.core.exceptions import ValidationError
from django.db import transaction

from operations.commercial import editable_data
from operations.services import event

from .models import Customer

CUSTOMER_FIELDS = (
    "full_name", "company_name", "email", "phone", "address", "city", "country",
)


@transaction.atomic
def save_customer(*, actor, data, record_id=None):
    editable_data(data, CUSTOMER_FIELDS)
    customer = Customer.objects.select_for_update().get(pk=record_id) if record_id else Customer()
    before = {field: getattr(customer, field) for field in CUSTOMER_FIELDS} if record_id else {}
    for field in CUSTOMER_FIELDS:
        setattr(customer, field, data[field])
    customer.full_clean()
    customer.save()
    after = {field: getattr(customer, field) for field in CUSTOMER_FIELDS}
    event(
        actor, "customer", customer.pk,
        "customer_updated" if record_id else "customer_created",
        before=before, after=after,
    )
    return customer
