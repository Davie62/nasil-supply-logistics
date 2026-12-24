from django.db.models import Count
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from accounts.models import EmployeeProfile
from core.permissions import staff_permission_required
from customers.models import Customer
from orders.models import Order
from quotations.models import Quote
from shipments.models import Shipment
from .presentation import (
    STAFF_MODULE_PERMISSIONS,
    dashboard_next_actions,
    dashboard_onboarding,
    dashboard_quick_actions,
    dashboard_workflow_steps,
    order_snapshot,
    percentage_split,
    shipment_bookings,
)


@staff_permission_required()
def dashboard(request):
    selected_range = request.GET.get("range", "30")
    booking_periods = (7, 30, 90)
    if selected_range not in {str(period) for period in booking_periods}:
        selected_range = "30"
    today = timezone.localdate()
    user = request.user
    context = {"selected_range": selected_range, "range_days": int(selected_range), "today": today}

    pending_quotes = None
    quote_total = None
    customer_count = None
    order_counts = None
    order_total = None
    status_counts = None
    overdue_count = 0

    if user.has_perm("shipments.view_shipment"):
        counts = dict(Shipment.objects.values("status").annotate(total=Count("pk")).values_list("status", "total"))
        status_counts = {status: counts.get(status, 0) for status in ("pending", "in_transit", "delivered", "cancelled")}
        total = sum(status_counts.values())
        stops, position = [], 0
        for status, color in (("pending", "--warning"), ("in_transit", "--info"), ("delivered", "--success"), ("cancelled", "--text-light")):
            end = position + (status_counts[status] * 100 / total if total else 0)
            stops.append(f"var({color}) {position:.2f}% {end:.2f}%")
            position = end
        shares = percentage_split(status_counts, total)
        overdue_count = Shipment.objects.filter(status__in=("pending", "in_transit"), estimated_delivery__lt=today).count()
        context.update(
            booking_periods=booking_periods,
            shipment_count=total,
            delivery_rate=shares["delivered"],
            shipment_trend=shipment_bookings(int(selected_range)),
            recent_shipments=Shipment.objects.select_related("quote__customer", "carrier").order_by("-created_at")[:6],
            status_breakdown=[{"code": status, "label": dict(Shipment.STATUS_CHOICES)[status], "count": count,
                               "share": shares[status]}
                              for status, count in status_counts.items()],
            active_shipments=status_counts["pending"] + status_counts["in_transit"],
            status_counts=status_counts,
            shipment_gradient="conic-gradient(" + ", ".join(stops) + ")" if total else "var(--border-color, #e5e7eb)",
        )
    if user.has_perm("quotations.view_quote"):
        pending_quotes = Quote.objects.filter(status="pending").count()
        quote_total = Quote.objects.count()
        context["pending_quotes"] = pending_quotes
    if user.has_perm("accounts.view_employeeprofile"):
        context["employee_count"] = EmployeeProfile.objects.filter(status="ACTIVE", user__is_active=True).count()
    if user.has_perm("customers.view_customer"):
        customer_count = Customer.objects.count()
        context["customer_count"] = customer_count
    if user.has_perm("orders.view_order"):
        raw_orders = dict(Order.objects.values("status").annotate(total=Count("pk")).values_list("status", "total"))
        snapshot = order_snapshot(raw_orders)
        order_counts = snapshot["counts"]
        order_total = snapshot["total"]
        context["orders_snapshot"] = snapshot

    context["quick_actions"] = dashboard_quick_actions(request)
    context["next_actions"] = dashboard_next_actions(
        request, pending_quotes=pending_quotes or 0, status_counts=status_counts,
        order_counts=order_counts, overdue_count=overdue_count,
    )
    context["workflow_steps"] = dashboard_workflow_steps(
        request, pending_quotes=pending_quotes or 0, status_counts=status_counts, order_counts=order_counts,
    )
    context["onboarding"] = dashboard_onboarding(
        request, customer_count=customer_count, quote_total=quote_total,
        shipment_count=context.get("shipment_count"), order_total=order_total,
    )
    context["has_module_access"] = any(user.has_perm(perm) for perm in STAFF_MODULE_PERMISSIONS)
    return render(request, "dashboard/dashboard.html", context)


@staff_permission_required()
def module_placeholder(request, module):
    """Keep legacy dashboard URLs working as redirects into the real modules."""
    destinations = {
        "shipments": "shipment_list",
        "quotations": "quotation_list",
        "employees": "staff_list",
        "reports": "operations_reports",
        "settings": "operations_settings",
    }
    destination = destinations.get(module)
    if destination is None:
        raise Http404
    return redirect(destination)
