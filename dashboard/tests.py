from datetime import timedelta

from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import NoReverseMatch, reverse
from django.utils import timezone

from accounts.models import User
from customers.models import Customer
from dashboard.presentation import percentage_split
from orders.services import add_line, save_order, transition_order
from quotations.models import Quote
from shipments.models import Shipment
from core.test_commercial_fixtures import CommercialFixtureMixin
from core.test_helpers import booked_shipment


class DashboardModuleTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="dashboard-user", email="dashboard@example.com", is_staff=True)

    def test_modules_require_authentication(self):
        for module in ("shipments", "quotations", "employees", "reports", "settings"):
            response = self.client.get(reverse(f"dashboard_{module}"))
            self.assertRedirects(response, f"/accounts/login/?next=/dashboard/{module}/")

    def test_existing_modules_redirect_to_correct_destination(self):
        self.user.user_permissions.add(*Permission.objects.filter(codename__startswith="view_"))
        self.client.force_login(self.user)
        for module, target in (("shipments", "shipment_list"), ("quotations", "quotation_list"), ("employees", "staff_list")):
            self.assertRedirects(self.client.get(reverse(f"dashboard_{module}")), reverse(target))

    def test_completed_modules_route_to_permission_checked_screens(self):
        self.client.force_login(self.user)
        for module, target in (("reports", "operations_reports"), ("settings", "operations_settings")):
            response = self.client.get(reverse(f"dashboard_{module}"))
            self.assertRedirects(response, reverse(target), fetch_redirect_response=False)
            self.assertEqual(self.client.get(reverse(target)).status_code, 403)

    def test_payments_is_not_enabled(self):
        with self.assertRaises(NoReverseMatch):
            reverse("payments")

    def test_dashboard_has_no_unauthorized_metrics_or_misleading_actions(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("dashboard"))
        self.assertNotIn("shipment_count", response.context)
        self.assertNotIn("employee_count", response.context)
        self.assertNotContains(response, "Record Payment")
        self.assertNotContains(response, "Add Employee")
        self.assertNotContains(response, "Shipment status distribution")
        self.assertNotContains(response, 'id="daily-bookings"')
        self.assertNotContains(response, "<span>Administrator</span>", html=True)
        self.assertFalse(response.context["has_module_access"])
        self.assertEqual(response.context["quick_actions"], [])
        self.assertEqual(response.context["next_actions"], [])
        self.assertEqual(response.context["workflow_steps"], [])
        self.assertFalse(response.context["onboarding"]["show"])
        self.assertContains(response, "Your account has no business module permissions")

    def test_chart_uses_actual_status_counts_including_cancelled(self):
        self.user.user_permissions.add(Permission.objects.get(codename="view_shipment"))
        customer = Customer.objects.create(full_name="Amina", email="amina@example.com", phone="0700000000")
        for status in ("pending", "delivered", "delivered", "cancelled"):
            booked_shipment(customer, status=status)
        self.client.force_login(self.user)
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.context["shipment_count"], 4)
        self.assertEqual(response.context["active_shipments"], 1)
        self.assertEqual(response.context["status_counts"]["cancelled"], 1)
        self.assertIn("var(--warning) 0.00% 25.00%", response.context["shipment_gradient"])
        self.assertIn("var(--success) 25.00% 75.00%", response.context["shipment_gradient"])

    def test_empty_chart_is_neutral(self):
        self.user.user_permissions.add(Permission.objects.get(codename="view_shipment"))
        self.client.force_login(self.user)
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.context["shipment_count"], 0)
        self.assertEqual(response.context["shipment_gradient"], "var(--border-color, #e5e7eb)")


class DashboardOperationalDataTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="operations", email="operations@example.com", is_staff=True)
        self.customer = Customer.objects.create(full_name="Private Customer", email="private@example.com", phone="0700000000")
        self.client.force_login(self.user)

    def grant(self, *codenames):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=codenames))

    def shipment(self, days_ago=0, status="pending", overdue=False):
        from datetime import timedelta
        from django.utils import timezone
        from unittest.mock import patch
        from shipments.workflows import update_shipment
        # Book an ETA while it is still in the future, then observe it today.
        now = timezone.now()
        with patch('django.utils.timezone.now', return_value=now - timedelta(days=days_ago)), patch('shipments.workflows.timezone.localdate', return_value=timezone.localdate() - timedelta(days=10)):
            shipment = booked_shipment(self.customer)
            if overdue:
                shipment = update_shipment(shipment_id=shipment.pk, actor=shipment.created_by, estimated_delivery=timezone.localdate() + timedelta(days=9))
            if status != 'pending':
                from shipments.workflows import transition_shipment
                if status in {'in_transit', 'delivered'}:
                    shipment = transition_shipment(shipment_id=shipment.pk, actor=shipment.created_by, target='in_transit')
                if status in {'delivered', 'cancelled'}:
                    shipment = transition_shipment(shipment_id=shipment.pk, actor=shipment.created_by, target=status, reason='Fixture closure')
        return shipment

    def test_booking_chart_respects_range_and_excludes_older_records(self):
        self.grant("view_shipment")
        self.shipment()
        self.shipment(days_ago=8)
        self.shipment(days_ago=8)
        self.shipment(days_ago=40)
        for period, total in (("7", 1), ("30", 3), ("90", 4)):
            with self.subTest(period=period):
                response = self.client.get(reverse("dashboard"), {"range": period})
                self.assertEqual(response.context["shipment_trend"]["total"], total)
                self.assertEqual(response.context["range_days"], int(period))
                self.assertEqual(len(response.context["shipment_trend"]["points"].split()), int(period))
                daily = response.context["shipment_trend"]["daily"]
                self.assertEqual(len(daily), int(period))
                self.assertEqual(sum(item["count"] for item in daily), total)
                self.assertEqual(daily[-1]["count"], 1)
                expected_peak_date = timezone.localdate() if period == "7" else timezone.localdate() - timedelta(days=8)
                self.assertEqual(response.context["shipment_trend"]["peak_date"], expected_peak_date)
        self.assertEqual(response.context["shipment_trend"]["peak"], 2)

    def test_invalid_date_ranges_fall_back_to_thirty_days(self):
        self.grant("view_shipment")
        for period in ("0", "-1", "999999999", "invalid"):
            with self.subTest(period=period):
                response = self.client.get(reverse("dashboard"), {"range": period})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context["range_days"], 30)
                self.assertEqual(response.context["shipment_trend"]["total"], 0)

    def test_recent_shipments_and_chart_are_absent_without_permission(self):
        shipment = self.shipment()
        response = self.client.get(reverse("dashboard"))
        self.assertNotIn("recent_shipments", response.context)
        self.assertNotIn("shipment_trend", response.context)
        self.assertNotContains(response, shipment.tracking_number)
        self.assertNotContains(response, "Private Customer")

    def test_read_only_shipments_show_records_without_edit_links(self):
        self.grant("view_shipment")
        shipment = self.shipment()
        response = self.client.get(reverse("dashboard"))
        self.assertContains(response, shipment.tracking_number)
        self.assertNotContains(response, reverse("shipment_update", args=[shipment.pk]))
        self.assertNotContains(response, reverse("shipment_create"))

    def test_notifications_are_permission_filtered_and_exclude_completed_shipments(self):
        from core.models import ContactMessage
        ContactMessage.objects.create(name="Private Enquiry", email="private@example.com", subject="Private Subject", message="Please call.")
        Quote.objects.create(customer=self.customer, pickup_location="Kampala", destination="Jinja", cargo_description="Goods", weight=10, status="pending")
        self.shipment(overdue=True)
        self.shipment(status="delivered", overdue=True)
        self.grant("view_contactmessage")
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.context["notification_count"], 1)
        self.assertEqual([item["label"] for item in response.context["operational_notifications"]], ["Unread enquiries"])
        self.assertNotContains(response, "Private Subject")
        self.grant("view_quote", "view_shipment")
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.context["notification_count"], 3)
        self.assertEqual(len(response.context["operational_notifications"]), 3)

    def test_notification_count_updates_after_enquiry_is_marked_read(self):
        from core.models import ContactMessage
        self.grant("view_contactmessage", "change_contactmessage")
        message = ContactMessage.objects.create(name="Amina", email="amina@example.com", subject="Delivery", message="Please call.")
        self.assertEqual(self.client.get(reverse("dashboard")).context["notification_count"], 1)
        self.client.post(reverse("contact_message_read", args=[message.pk]))
        self.assertEqual(self.client.get(reverse("dashboard")).context["notification_count"], 0)

    def test_operational_drilldowns_filter_the_actual_records(self):
        from core.models import ContactMessage
        self.grant("view_shipment", "view_quote", "view_contactmessage")
        overdue = self.shipment(overdue=True)
        self.shipment(overdue=True, status="delivered")
        self.shipment()
        response = self.client.get(reverse("shipment_list"), {"overdue": "1"})
        self.assertEqual(len(response.context["rows"]), 1)
        self.assertEqual(response.context["rows"][0]["values"][0], overdue.tracking_number)
        self.assertEqual(response.context["active_filter"], "Overdue shipments")
        self.assertEqual(len(self.client.get(reverse("shipment_list"), {"status": "pending"}).context["rows"]), 2)
        self.assertEqual(len(self.client.get(reverse("shipment_list"), {"status": "invalid"}).context["rows"]), 3)
        Quote.objects.create(customer=self.customer, pickup_location="Kampala", destination="Jinja", cargo_description="Goods", weight=10, status="pending")
        self.assertEqual(len(self.client.get(reverse("quotation_list"), {"status": "pending"}).context["rows"]), 1)
        ContactMessage.objects.create(name="Unread", email="unread@example.com", subject="Enquiry", message="Hello")
        ContactMessage.objects.create(name="Read", email="read@example.com", subject="Enquiry", message="Hello", is_read=True)
        self.assertEqual(len(self.client.get(reverse("contact_message_list"), {"unread": "1"}).context["rows"]), 1)


class PercentageSplitTests(TestCase):
    def test_shares_use_largest_remainder_and_total_100(self):
        self.assertEqual(percentage_split({"a": 1, "b": 1, "c": 1}, 3), {"a": 34, "b": 33, "c": 33})
        self.assertEqual(percentage_split({"a": 1, "b": 2}, 3), {"a": 33, "b": 67})
        self.assertEqual(percentage_split({"a": 1, "b": 1, "c": 1, "d": 1}, 4), {"a": 25, "b": 25, "c": 25, "d": 25})
        cases = (
            {"pending": 1, "in_transit": 1, "delivered": 1, "cancelled": 0},
            {"pending": 7, "in_transit": 11, "delivered": 23, "cancelled": 2},
            {"pending": 0, "in_transit": 0, "delivered": 5, "cancelled": 0},
        )
        for counts in cases:
            shares = percentage_split(counts, sum(counts.values()))
            self.assertEqual(sum(shares.values()), 100)
            self.assertTrue(all(isinstance(value, int) for value in shares.values()))

    def test_empty_counts_return_zero_without_division(self):
        self.assertEqual(percentage_split({"pending": 0, "delivered": 0}, 0), {"pending": 0, "delivered": 0})


class DashboardOverviewWidgetTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="overview-user", email="overview@example.com", is_staff=True)
        self.customer = Customer.objects.create(full_name="Overview Customer", email="overview-customer@example.com", phone="0700000000")
        self.client.force_login(self.user)

    def grant(self, *codenames):
        self.user.user_permissions.add(*Permission.objects.filter(codename__in=codenames))

    def test_no_permission_account_gets_guidance_without_widgets(self):
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.context["quick_actions"], [])
        self.assertEqual(response.context["next_actions"], [])
        self.assertEqual(response.context["workflow_steps"], [])
        self.assertFalse(response.context["onboarding"]["show"])
        self.assertNotIn("orders_snapshot", response.context)
        self.assertContains(response, "Your account has no business module permissions")

    def test_module_access_hides_empty_permission_alert(self):
        self.grant("view_contactmessage")
        response = self.client.get(reverse("dashboard"))
        self.assertTrue(response.context["has_module_access"])

    def test_first_run_onboarding_is_hidden_once_records_exist(self):
        self.grant("view_shipment")
        response = self.client.get(reverse("dashboard"))
        self.assertTrue(response.context["onboarding"]["show"])
        self.assertEqual(response.context["onboarding"]["total"], 1)
        self.assertEqual(response.context["onboarding"]["completed"], 0)
        self.assertEqual(response.context["onboarding"]["percent"], 0)

        booked_shipment(self.customer)
        response = self.client.get(reverse("dashboard"))
        self.assertFalse(response.context["onboarding"]["show"])
        self.assertEqual(response.context["onboarding"]["completed"], 1)

    def test_onboarding_offers_read_only_destination_without_create_permission(self):
        self.grant("view_order")
        response = self.client.get(reverse("dashboard"))
        onboarding = response.context["onboarding"]
        self.assertTrue(onboarding["show"])
        self.assertEqual(onboarding["steps"][0]["label"], "Create a customer order")
        self.assertEqual(onboarding["steps"][0]["action_label"], "View orders")
        self.assertEqual(onboarding["steps"][0]["url"], reverse("orders:orders_list"))

    def test_quick_actions_only_include_permitted_creates(self):
        self.grant("view_shipment", "view_quote", "view_customer", "view_order")
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.context["quick_actions"], [])

        self.grant("add_shipment")
        response = self.client.get(reverse("dashboard"))
        self.assertEqual([item["label"] for item in response.context["quick_actions"]], ["New shipment"])
        self.assertTrue(response.context["quick_actions"][0]["primary"])

        self.grant("add_quote", "add_order", "add_customer")
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(
            [item["label"] for item in response.context["quick_actions"]],
            ["New shipment", "New quotation", "New customer", "New order"],
        )

    def test_next_actions_and_workflow_steps_follow_record_state(self):
        self.grant("view_shipment")
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.context["next_actions"], [])
        self.assertEqual(
            [(step["title"], step["state"]) for step in response.context["workflow_steps"]],
            [("Prepare dispatch", "clear"), ("Follow up deliveries", "clear")],
        )

        booked_shipment(self.customer, status="pending")
        response = self.client.get(reverse("dashboard"))
        self.assertEqual([item["key"] for item in response.context["next_actions"]], ["shipments_pending"])
        self.assertEqual(response.context["workflow_steps"][0]["state"], "active")

        booked_shipment(self.customer, status="in_transit")
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(
            [item["key"] for item in response.context["next_actions"]],
            ["shipments_pending", "shipments_transit"],
        )
        self.assertEqual([step["state"] for step in response.context["workflow_steps"]], ["active", "active"])

    def test_workflow_steps_are_limited_to_permitted_modules(self):
        self.grant("view_quote")
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(
            [(step["title"], step["state"]) for step in response.context["workflow_steps"]],
            [("Review quotations", "clear")],
        )
        self.assertEqual(response.context["next_actions"], [])


class DashboardOrderSnapshotTests(CommercialFixtureMixin, TestCase):
    def make_order(self, quote):
        order = save_order(actor=self.maker, data={"quote": quote, "notes": ""})
        add_line(actor=self.maker, record_id=order.pk, stock=self.stock, quantity_value=5, unit_price=20)
        return order

    def test_orders_snapshot_is_permission_gated_and_links_to_filtered_lists(self):
        submitted = self.make_order(self.quote)
        submitted = transition_order(actor=self.maker, record_id=submitted.pk, target="submitted")
        second_quote = booked_shipment(self.customer).quote
        approved = self.make_order(second_quote)
        approved = transition_order(actor=self.maker, record_id=approved.pk, target="submitted")
        transition_order(actor=self.approver, record_id=approved.pk, target="approved")

        viewer = User.objects.create_user(username="order-viewer", email="viewer@example.com", is_staff=True)
        viewer.user_permissions.add(Permission.objects.get(codename="view_order"))
        self.client.force_login(viewer)
        response = self.client.get(reverse("dashboard"))
        snapshot = response.context["orders_snapshot"]
        self.assertEqual(snapshot["total"], 2)
        self.assertEqual(snapshot["submitted"], 1)
        self.assertEqual(snapshot["approved"], 1)
        self.assertEqual(snapshot["shipped"], 0)
        self.assertEqual(
            [(item["label"], item["count"], item["url"]) for item in snapshot["items"]],
            [
                ("Awaiting approval", 1, reverse("orders:orders_list") + "?status=submitted"),
                ("Ready to fulfill", 1, reverse("orders:orders_list") + "?status=approved"),
                ("In transit", 0, reverse("orders:orders_list") + "?status=shipped"),
            ],
        )
        self.assertEqual(
            [item["key"] for item in response.context["next_actions"]],
            ["orders_submitted", "orders_approved"],
        )

        outsider = User.objects.create_user(username="order-outsider", email="order-outsider@example.com", is_staff=True)
        self.client.force_login(outsider)
        response = self.client.get(reverse("dashboard"))
        self.assertNotIn("orders_snapshot", response.context)

    def test_empty_orders_snapshot_shows_clear_workflow_state(self):
        viewer = User.objects.create_user(username="order-tracker", email="tracker@example.com", is_staff=True)
        viewer.user_permissions.add(Permission.objects.get(codename="view_order"))
        self.client.force_login(viewer)
        response = self.client.get(reverse("dashboard"))
        self.assertTrue(response.context["orders_snapshot"]["total"] == 0)
        self.assertEqual(
            [(step["title"], step["state"]) for step in response.context["workflow_steps"]],
            [("Orders", "clear")],
        )
