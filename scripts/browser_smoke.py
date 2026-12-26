"""Run explicitly via manage.py test scripts.browser_smoke, on disposable test data."""
import os
import secrets
from pathlib import Path

from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import override_settings
from playwright.sync_api import sync_playwright

from accounts.models import User
from core.models import ContactMessage
from quotations.models import Quote

PUBLIC = ("", "about/", "services/", "industries/", "coverage/", "quote/", "contact/",
          "faq/", "privacy/", "terms/", "cookies/", "track/", "accounts/login/", "portal/login/")
WIDTHS = (320, 375, 390, 768, 1024, 1440, 1920)


@override_settings(NOTIFICATIONS_DELIVERY_ENABLED=False, INTEGRATIONS_DELIVERY_ENABLED=False,
                   SECURITY_REQUIRE_STAFF_MFA=False, HEALTHCHECK_BROKER=False)
class BrowserTests(StaticLiveServerTestCase):
    host = "127.0.0.1"

    def test_journeys(self):
        password = secrets.token_urlsafe(24)
        User.objects.create_user(username="qa-staff", email="staff@example.test",
                                 password=password, is_staff=True)
        issues = set()
        with sync_playwright() as pw:
            engine = os.environ.get("QA_BROWSER", "chromium")
            browser = getattr(pw, engine).launch(executable_path=os.getenv("QA_EXECUTABLE"))
            page = browser.new_page(reduced_motion="reduce")
            page.set_default_timeout(20000)
            page.set_default_navigation_timeout(60000)
            page.on("pageerror", lambda e: issues.add(str(e)))
            page.on("response", lambda r: issues.add(f"{r.status} {r.url}") if r.status >= 400 else None)
            page.route("**/*", lambda r: r.continue_() if r.request.url.startswith(self.live_server_url + "/")
                       else r.abort())
            for path in PUBLIC:
                page.set_viewport_size({"width": 375, "height": 850})
                response = page.goto(self.live_server_url + "/" + path)
                self.assertEqual(response.status, 200, path)
                page.evaluate("document.fonts.ready")
                for width in WIDTHS:
                    page.set_viewport_size({"width": width, "height": 850})
                    overflow = page.evaluate("document.documentElement.scrollWidth - innerWidth")
                    if overflow > 1:
                        issues.add(f"/{path} {width}px overflow={overflow}")
                if os.getenv("QA_AXE"):
                    page.evaluate(Path(os.environ["QA_AXE"]).read_text(encoding="utf8") + "\n;void 0")
                    violations = page.evaluate("""async () => (await axe.run()).violations.map(
                        v => [v.id, v.impact, v.nodes.length, v.nodes[0].target])""")
                    if violations:
                        print(path, violations, flush=True)
                        for rule, impact, count, _ in violations:
                            if impact in {"critical", "serious"}:
                                issues.add(f"/{path} {rule} ({count})")
            page.set_viewport_size({"width": 375, "height": 850})
            page.goto(self.live_server_url + "/")
            page.locator(".site-menu-toggle").click()
            page.wait_for_selector('#website-menu:not([inert])')
            page.locator('#website-menu [aria-label="Close navigation"]').click()
            page.wait_for_selector('#website-menu[inert]', state="attached")
            for path, fields in [
                ("contact/", dict(name="Test Visitor", email="test@example.com",
                                  subject="Delivery", message="Please confirm delivery.")),
                ("quote/", dict(full_name="Test Visitor", company_name="QA",
                                email="test@example.com", phone="+256700000001",
                                pickup_location="Kampala", destination="Jinja",
                                cargo_description="Food", weight="12.5")),
            ]:
                page.goto(self.live_server_url + "/" + path)
                for name, value in fields.items():
                    page.locator(f'.public-form [name="{name}"]').fill(value)
                with page.expect_navigation():
                    page.locator('.public-form button[type="submit"]').click()
            page.goto(self.live_server_url + "/dashboard/")
            self.assertIn("/accounts/login/", page.url)
            page.fill("#username", "qa-staff")
            page.fill("#password", password)
            page.press("#password", "Enter")
            page.wait_for_url("**/dashboard/")
            for endpoint in ("healthz", "readyz"):
                self.assertEqual(page.request.get(self.live_server_url + "/" + endpoint).status, 200)
            browser.close()
        self.assertEqual(ContactMessage.objects.count(), 1)
        self.assertEqual(Quote.objects.count(), 1)
        self.assertFalse(issues, sorted(issues))
