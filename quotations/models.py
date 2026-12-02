from decimal import Decimal, ROUND_HALF_UP

from django.db import models
from django.db.models import Sum
from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils import timezone
from core.workflow_models import WorkflowChild, WorkflowModel
from core.business_rules import calculate_price, decimal_value
import uuid

CUSTOMER_DECISION_CHOICES = (("accepted", "Accepted"), ("declined", "Declined"))

class Quote(WorkflowModel):
    STATUS_CHOICES = (
        ('pending', 'Pending'),
        ('reviewed', 'Reviewed'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
    )

    quote_number = models.CharField(max_length=50, unique=True, db_index=True, blank=True)
    customer = models.ForeignKey('customers.Customer', on_delete=models.PROTECT, related_name='quotes')
    service = models.ForeignKey('logistics.Service', on_delete=models.SET_NULL, null=True, blank=True, related_name='quotes')
    pickup_location = models.CharField(max_length=255)
    destination = models.CharField(max_length=255)
    transport_mode = models.CharField(max_length=100, blank=True, null=True)
    cargo_description = models.TextField()
    weight = models.DecimalField(max_digits=10, decimal_places=2, help_text="Weight in kg")
    cargo_value = models.DecimalField(max_digits=15, decimal_places=2, blank=True, null=True)
    special_instructions = models.TextField(blank=True, null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending', db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    trade_type = models.CharField(max_length=20, choices=[("local", "Local"), ("international", "International")], default="local")
    currency = models.CharField(max_length=3, default="UGX", editable=False)
    base_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    rate_per_kg = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    surcharge = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    discount = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    tax_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    subtotal = models.DecimalField(max_digits=15, decimal_places=2, default=0, editable=False)
    tax_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0, editable=False)
    total_amount = models.DecimalField(max_digits=15, decimal_places=2, default=0, editable=False)
    valid_until = models.DateField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="prepared_quotes", editable=False)
    prepared_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="priced_quotes", editable=False)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="approved_quotes", editable=False)
    approved_at = models.DateTimeField(null=True, blank=True, editable=False)
    customer_decision = models.CharField(max_length=10, choices=CUSTOMER_DECISION_CHOICES, blank=True, default="", editable=False)
    customer_decision_note = models.TextField(max_length=2000, blank=True, default="", editable=False)
    customer_decided_at = models.DateTimeField(null=True, blank=True, editable=False)
    customer_decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="customer_quote_decisions", editable=False)

    class Meta:
        permissions = [("approve_quote", "Can approve quotations"), ("approve_high_value_quote", "Can approve quotations above the configured threshold")]
        constraints = [
            models.CheckConstraint(condition=models.Q(trade_type__in=["local", "international"], currency__in=["UGX", "USD"]), name="quote_supported_trade_currency"),
            models.CheckConstraint(condition=models.Q(weight__gt=0), name="quote_positive_weight"),
            models.CheckConstraint(condition=models.Q(cargo_value__isnull=True) | models.Q(cargo_value__gte=0), name="quote_nonnegative_cargo_value"),
            models.CheckConstraint(condition=models.Q(base_amount__gte=0, rate_per_kg__gte=0, surcharge__gte=0, discount__gte=0, subtotal__gte=0, tax_amount__gte=0, total_amount__gte=0, tax_rate__gte=0, tax_rate__lte=100), name="quote_valid_pricing"),
            models.CheckConstraint(condition=models.Q(status__in=["pending", "reviewed", "approved", "rejected"]), name="quote_valid_status"),
        ]

    def clean(self):
        super().clean()
        from operations.policy import currency_for_scope
        previous = type(self).objects.filter(pk=self.pk).values("trade_type", "currency").first() if self.pk else None
        self.currency = previous["currency"] if previous and previous["trade_type"] == self.trade_type else currency_for_scope(self.trade_type)
        if not self.currency:
            raise ValidationError({"trade_type": "Choose local or international."})
        self.subtotal, self.tax_amount, self.total_amount = calculate_price(
            weight=self.weight, base_amount=self.base_amount, rate_per_kg=self.rate_per_kg,
            surcharge=self.surcharge, discount=self.discount, tax_rate=self.tax_rate,
            line_total=self.line_items_total(),
        )

    def line_items_total(self):
        """Sum of priced service lines; unsaved quotations have none yet."""
        if not self.pk:
            return Decimal("0")
        return self.lines.aggregate(value=Sum("line_total"))["value"] or Decimal("0")

    @property
    def is_expired(self):
        return bool(self.valid_until and self.valid_until < timezone.localdate())

    @property
    def is_open_for_customer_decision(self):
        """Only an approved, unexpired offer can be answered once."""
        return self.status == "approved" and not self.customer_decision and not self.is_expired

    def save(self, *args, **kwargs):
        if not self.quote_number:
            self.quote_number = f"QT-{uuid.uuid4().hex[:8].upper()}"
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.quote_number} - {self.customer.full_name}"


class QuoteLine(WorkflowChild):
    """Optional priced service added on top of the weight-based freight charge."""

    quote = models.ForeignKey(Quote, on_delete=models.PROTECT, related_name="lines")
    position = models.PositiveSmallIntegerField(default=0)
    description = models.CharField(max_length=255)
    quantity = models.DecimalField(max_digits=15, decimal_places=3, default=1)
    unit = models.CharField(max_length=30, blank=True)
    unit_price = models.DecimalField(max_digits=15, decimal_places=2)
    line_total = models.DecimalField(max_digits=15, decimal_places=2, default=0, editable=False)

    class Meta:
        ordering = ["position", "pk"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(quantity__gt=0, unit_price__gte=0, line_total__gte=0),
                name="quote_line_valid_amounts",
            ),
        ]

    def clean(self):
        super().clean()
        self.quantity = decimal_value(self.quantity, "Quantity", Decimal("0.001"))
        self.unit_price = decimal_value(self.unit_price, "Unit price")
        self.line_total = (self.quantity * self.unit_price).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

    def __str__(self):
        return self.description
