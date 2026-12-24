"""Presentation data shared by internal dashboard templates."""
from datetime import timedelta
from decimal import Decimal
from math import ceil

from django.db.models import Count
from django.db.models.functions import TruncDate
from django.urls import reverse
from django.utils import timezone

from core.models import ContactMessage
from quotations.models import Quote
from shipments.models import Shipment


ORDER_STATUS_KEYS = ("draft", "submitted", "approved", "fulfilled", "shipped", "closed", "cancelled")

STAFF_MODULE_PERMISSIONS = (
    "shipments.view_shipment",
    "quotations.view_quote",
    "orders.view_order",
    "customers.view_customer",
    "operations.view_inventoryitem",
    "inventory.view_product",
    "procurement.view_procurementrequest",
    "fleet.view_vehicle",
    "logistics.view_carrier",
    "logistics.view_service",
    "core.view_contactmessage",
    "accounts.view_employeeprofile",
    "organization.view_company",
    "finance.view_payment",
    "integrations.view_integrationjob",
    "payments.view_invoice",
    "operations.view_reports",
    "operations.view_businesssettings",
)


def _plural(count, singular, plural=None):
    return singular if count == 1 else (plural or singular + "s")


def percentage_split(counts, total):
    """Return whole-number shares that add up to 100 when total > 0.

    Uses the largest-remainder method so every visible percentage uses the same
    rounding rule and the legend never totals 99% or 101%.
    """
    if not total:
        return {key: 0 for key in counts}
    exact = {key: (Decimal(count) * Decimal(100)) / Decimal(total) for key, count in counts.items()}
    shares = {key: int(value) for key, value in exact.items()}
    remaining = 100 - sum(shares.values())
    if remaining > 0:
        ranked = sorted(
            enumerate(counts),
            key=lambda pair: (-(exact[pair[1]] - shares[pair[1]]), pair[0]),
        )
        for _, key in ranked[:remaining]:
            shares[key] += 1
    return shares


def operational_notifications(request):
    if hasattr(request, "_operational_notifications"):
        return request._operational_notifications
    items = []
    if request.user.has_perm("inventory.view_stocklevel"):
        from inventory.models import StockLevel
        from django.db.models import F
        low = StockLevel.objects.filter(product__is_active=True, item__is_active=True, item__quantity__lte=F("item__reorder_level")).count()
        if low:
            items.append({"label": "Low-stock alerts", "detail": "Warehouse stock is at or below reorder level", "count": low,
                          "url": reverse("inventory:stock_list") + "?low=1", "icon": "boxes", "tone": "warning"})
    from operations.policy import business_policy
    policy = business_policy()
    if request.user.has_perm("core.view_contactmessage") and (not policy or policy.notify_enquiries):
        count = ContactMessage.objects.filter(is_read=False).count()
        if count:
            items.append({"label": "Unread enquiries", "detail": "Customer messages need a response", "count": count,
                          "url": reverse("contact_message_list") + "?unread=1", "icon": "envelope", "tone": "info"})
    if request.user.has_perm("quotations.view_quote") and (not policy or policy.notify_quotations):
        count = Quote.objects.filter(status="pending").count()
        if count:
            items.append({"label": "Quotations to review", "detail": "New requests awaiting review", "count": count,
                          "url": reverse("quotation_list") + "?status=pending", "icon": "file-earmark-text", "tone": "warning"})
    if request.user.has_perm("shipments.view_shipment") and (not policy or policy.notify_overdue):
        count = Shipment.objects.filter(status__in=("pending", "in_transit"), estimated_delivery__lt=timezone.localdate()).count()
        if count:
            items.append({"label": "Overdue shipments", "detail": "Estimated delivery date has passed", "count": count,
                          "url": reverse("shipment_list") + "?overdue=1", "icon": "truck", "tone": "danger"})
    result = {"operational_notifications": items, "notification_count": sum(item["count"] for item in items)}
    request._operational_notifications = result
    return result


def shipment_bookings(days):
    """Count bookings by creation date, never infer historical delivery events."""
    today = timezone.localdate()
    start = today - timedelta(days=days - 1)
    records = Shipment.objects.filter(created_at__date__gte=start, created_at__date__lte=today)
    daily_counts = dict(records.annotate(day=TruncDate("created_at")).values("day").annotate(total=Count("pk")).values_list("day", "total"))
    dates = [start + timedelta(days=offset) for offset in range(days)]
    values = [daily_counts.get(day, 0) for day in dates]
    peak = max(values, default=0)
    peak_date = dates[values.index(peak)] if peak else None
    step = max(1, ceil(peak / 4))
    maximum = step * 4
    points = " ".join(f"{40 + index * 580 / (days - 1):.2f},{180 - value * 160 / maximum:.2f}" for index, value in enumerate(values))
    indexes = sorted({0, (days - 1) // 4, (days - 1) // 2, (days - 1) * 3 // 4, days - 1})
    return {
        "total": sum(values), "average": sum(values) / days, "peak": peak, "peak_date": peak_date,
        "daily": [{"date": day.strftime("%d %b %Y"), "count": count} for day, count in zip(dates, values)],
        "points": points, "area_points": "40,180 " + points + " 620,180",
        "grid": [{"y": 180 - index * 40, "label": step * index} for index in range(5)],
        "labels": [{"x": f"{40 + index * 580 / (days - 1):.2f}", "label": dates[index].strftime("%d %b")} for index in indexes],
    }


def order_snapshot(raw_counts):
    """Build the permission-checked Orders overview snapshot from grouped counts."""
    counts = {key: raw_counts.get(key, 0) for key in ORDER_STATUS_KEYS}
    list_url = reverse("orders:orders_list")
    items = [
        {"code": "submitted", "label": "Awaiting approval", "count": counts["submitted"], "url": f"{list_url}?status=submitted", "tone": "warning"},
        {"code": "approved", "label": "Ready to fulfill", "count": counts["approved"], "url": f"{list_url}?status=approved", "tone": "info"},
        {"code": "shipped", "label": "In transit", "count": counts["shipped"], "url": f"{list_url}?status=shipped", "tone": "info"},
    ]
    return {
        "total": sum(counts.values()), "counts": counts, "items": items,
        "submitted": counts["submitted"], "approved": counts["approved"], "shipped": counts["shipped"],
        "list_url": list_url, "home_url": reverse("orders:home"),
    }


def dashboard_quick_actions(request):
    """Return create shortcuts the signed-in user can actually open."""
    user = request.user
    actions = []
    if user.has_perm("shipments.view_shipment") and user.has_perm("shipments.add_shipment") and user.has_perm("quotations.view_quote"):
        actions.append({"label": "New shipment", "url": reverse("shipment_create"), "icon": "truck", "primary": False})
    if user.has_perm("quotations.view_quote") and user.has_perm("quotations.add_quote"):
        actions.append({"label": "New quotation", "url": reverse("quotation_create"), "icon": "file-earmark-text", "primary": False})
    if user.has_perm("customers.view_customer") and user.has_perm("customers.add_customer"):
        actions.append({"label": "New customer", "url": reverse("customer_create"), "icon": "person-plus", "primary": False})
    if user.has_perm("orders.view_order") and user.has_perm("orders.add_order") and user.has_perm("quotations.view_quote"):
        actions.append({"label": "New order", "url": reverse("orders:orders_create"), "icon": "bag-plus", "primary": False})

    if actions:
        actions[0]["primary"] = True
    return actions


def dashboard_next_actions(request, *, pending_quotes=0, status_counts=None, order_counts=None, overdue_count=0):
    """Current work items that need a decision or follow-up, permission-gated."""
    user = request.user
    actions = []
    if user.has_perm("shipments.view_shipment") and overdue_count:
        actions.append({
            "key": "overdue", "label": "Resolve overdue shipments",
            "detail": f"{overdue_count} active {_plural(overdue_count, 'shipment')} past the estimated delivery date",
            "count": overdue_count, "url": reverse("shipment_list") + "?overdue=1",
            "action": "Review", "icon": "exclamation-triangle", "tone": "danger",
        })
    if user.has_perm("quotations.view_quote") and pending_quotes:
        actions.append({
            "key": "quotations", "label": "Review pending quotations",
            "detail": f"{pending_quotes} {_plural(pending_quotes, 'request')} awaiting review",
            "count": pending_quotes, "url": reverse("quotation_list") + "?status=pending",
            "action": "Review", "icon": "file-earmark-text", "tone": "warning",
        })
    if user.has_perm("orders.view_order") and order_counts:
        submitted = order_counts.get("submitted", 0)
        if submitted:
            actions.append({
                "key": "orders_submitted", "label": "Approve submitted orders",
                "detail": f"{submitted} {_plural(submitted, 'order')} waiting for approval",
                "count": submitted, "url": reverse("orders:orders_list") + "?status=submitted",
                "action": "Review", "icon": "bag-check", "tone": "warning",
            })
        approved = order_counts.get("approved", 0)
        if approved:
            actions.append({
                "key": "orders_approved", "label": "Fulfill approved orders",
                "detail": f"{approved} {_plural(approved, 'order')} ready to fulfill",
                "count": approved, "url": reverse("orders:orders_list") + "?status=approved",
                "action": "Open", "icon": "box-seam", "tone": "info",
            })
    if user.has_perm("shipments.view_shipment") and status_counts:
        pending = status_counts.get("pending", 0)
        if pending:
            actions.append({
                "key": "shipments_pending", "label": "Prepare pending shipments",
                "detail": f"{pending} {_plural(pending, 'shipment')} waiting for dispatch",
                "count": pending, "url": reverse("shipment_list") + "?status=pending",
                "action": "Open", "icon": "truck", "tone": "info",
            })
        in_transit = status_counts.get("in_transit", 0)
        if in_transit:
            actions.append({
                "key": "shipments_transit", "label": "Follow up in-transit shipments",
                "detail": f"{in_transit} {_plural(in_transit, 'shipment')} on the way",
                "count": in_transit, "url": reverse("shipment_list") + "?status=in_transit",
                "action": "Open", "icon": "geo-alt", "tone": "info",
            })
    return actions


def dashboard_workflow_steps(request, *, pending_quotes=0, status_counts=None, order_counts=None):
    """State-aware next steps: counts come from records the user may view."""
    user = request.user
    steps = []

    def add(title, detail, url, state, icon):
        steps.append({
            "number": f"{len(steps) + 1:02d}", "title": title, "detail": detail,
            "url": url, "state": state, "icon": icon,
        })

    if user.has_perm("quotations.view_quote"):
        if pending_quotes:
            add("Review quotations", f"{pending_quotes} {_plural(pending_quotes, 'quotation')} awaiting review",
                reverse("quotation_list") + "?status=pending", "active", "file-earmark-text")
        else:
            add("Review quotations", "No quotations waiting for review",
                reverse("quotation_list"), "clear", "file-earmark-text")
    if user.has_perm("orders.view_order") and order_counts is not None:
        submitted = order_counts.get("submitted", 0)
        approved = order_counts.get("approved", 0)
        shipped = order_counts.get("shipped", 0)
        if submitted:
            add("Approve submitted orders", f"{submitted} {_plural(submitted, 'order')} awaiting approval",
                reverse("orders:orders_list") + "?status=submitted", "active", "bag-check")
        if approved:
            add("Fulfill approved orders", f"{approved} {_plural(approved, 'order')} ready to fulfill",
                reverse("orders:orders_list") + "?status=approved", "active", "box-seam")
        if shipped:
            add("Track shipped orders", f"{shipped} {_plural(shipped, 'order')} in transit",
                reverse("orders:orders_list") + "?status=shipped", "active", "geo-alt")
        if not (submitted or approved or shipped):
            add("Orders", "No orders need action right now",
                reverse("orders:orders_list"), "clear", "bag-check")
    if user.has_perm("shipments.view_shipment") and status_counts is not None:
        pending = status_counts.get("pending", 0)
        in_transit = status_counts.get("in_transit", 0)
        if pending:
            add("Prepare dispatch", f"{pending} {_plural(pending, 'shipment')} waiting for dispatch",
                reverse("shipment_list") + "?status=pending", "active", "truck")
        else:
            add("Prepare dispatch", "No shipments waiting for dispatch",
                reverse("shipment_list"), "clear", "truck")
        if in_transit:
            add("Follow up deliveries", f"{in_transit} {_plural(in_transit, 'shipment')} in transit",
                reverse("shipment_list") + "?status=in_transit", "active", "geo-alt")
        else:
            add("Follow up deliveries", "No shipments currently in transit",
                reverse("shipment_list"), "clear", "geo-alt")
    return steps


def dashboard_onboarding(request, *, customer_count=None, quote_total=None, shipment_count=None, order_total=None):
    """First-run checklist shown while every permitted core area is still empty."""
    user = request.user
    steps = []

    def add(label, detail, count, url, action_label, icon):
        steps.append({
            "label": label, "detail": detail, "done": bool(count),
            "url": url, "action_label": action_label, "icon": icon,
        })

    if user.has_perm("customers.view_customer") and customer_count is not None:
        can_create = user.has_perm("customers.add_customer")
        add("Add a customer", "Customer contact details power quotations and shipments.", customer_count,
            reverse("customer_create") if can_create else reverse("customer_list"),
            "Add customer" if can_create else "View customers", "people")
    if user.has_perm("quotations.view_quote") and quote_total is not None:
        can_create = user.has_perm("quotations.add_quote")
        add("Prepare a quotation", "Price a request and send it into the review workflow.", quote_total,
            reverse("quotation_create") if can_create else reverse("quotation_list"),
            "New quotation" if can_create else "View quotations", "file-earmark-text")
    if user.has_perm("shipments.view_shipment") and shipment_count is not None:
        can_create = user.has_perm("shipments.add_shipment") and user.has_perm("quotations.view_quote")
        add("Book a shipment", "Turn an approved quotation into a tracked dispatch.", shipment_count,
            reverse("shipment_create") if can_create else reverse("shipment_list"),
            "New shipment" if can_create else "View shipments", "truck")
    if user.has_perm("orders.view_order") and order_total is not None:
        can_create = user.has_perm("orders.add_order") and user.has_perm("quotations.view_quote")
        add("Create a customer order", "Connect approved quotations, stock and delivery.", order_total,
            reverse("orders:orders_create") if can_create else reverse("orders:orders_list"),
            "New order" if can_create else "View orders", "bag-check")
    completed = sum(1 for step in steps if step["done"])
    total = len(steps)
    return {
        "show": total > 0 and completed == 0,
        "steps": steps, "completed": completed, "total": total, "remaining": total - completed,
        "percent": round(completed * 100 / total) if total else 0,
    }
