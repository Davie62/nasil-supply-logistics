from unittest.mock import patch

from django.db import IntegrityError
from django.template.loader import render_to_string
from django.test import TestCase
from django.urls import reverse

from core.models import ContactMessage
from customers.models import Customer
from quotations.models import Quote


class PublicSubmissionTests(TestCase):
    def setUp(self):
        self.quote_data = {
            "full_name": "Amina Namusoke", "company_name": "Amina Foods",
            "email": "AMINA@example.com", "phone": "+256700000001",
            "pickup_location": "Kampala", "destination": "Jinja",
            "cargo_description": "Food", "weight": "12.50",
        }
        self.contact_data = {"name": "Amina", "lastname": "Namusoke",
                             "email": "AMINA@example.com", "subject": "Delivery", "message": "Please call me."}

    def test_start_quote_keeps_contact_details_without_submitting(self):
        response = self.client.post(reverse("quote"), {**self.quote_data, "intent": "start"})
        form = response.context["form"]
        self.assertFalse(form.is_bound)
        for key in ("full_name", "email"):
            self.assertEqual(form[key].value(), self.quote_data[key])
        self.assertFalse(Customer.objects.exists())
        self.assertFalse(Quote.objects.exists())

    def test_public_home_uses_local_assets_and_posts_contact_details(self):
        response = self.client.get(reverse("home"))
        self.assertContains(response, 'method="post" action="%s"' % reverse("quote"))
        self.assertContains(response, 'name="intent" value="start"')
        self.assertContains(response, 'fetchpriority="high"')
        self.assertContains(response, 'srcset=')
        for legacy in ("fq_email", "fonts.googleapis.com", "jquery", "owl.carousel"):
            self.assertNotContains(response, legacy)

    def test_public_pages_keep_quote_and_tracking_access(self):
        for page in ("home", "about", "services", "industries", "coverage", "quote",
                     "contact", "faq", "privacy", "terms", "cookies"):
            with self.subTest(page=page):
                response = self.client.get(reverse(page))
                self.assertContains(response, f'href="{reverse("public_tracking")}"')
                self.assertContains(response, f'href="{reverse("quote")}"')
                self.assertContains(response, "css/public.css")
                self.assertContains(response, "images/web/port-640.webp")

    def test_supply_gallery_has_seven_quote_links_and_a_static_fallback(self):
        response = self.client.get(reverse("home"))
        self.assertContains(response, 'class="gallery-controls" role="group" aria-label="Gallery controls" hidden')
        self.assertContains(response, 'data-play aria-label="Pause automatic scrolling"')
        self.assertContains(response, 'data-step="-1" aria-label="Previous category"')
        self.assertContains(response, 'data-step="1" aria-label="Next category"')
        self.assertContains(response, 'role="status" aria-live="polite"')
        self.assertContains(response, 'data-gallery-status')
        self.assertContains(response, 'id="supply-gallery-hint"')
        self.assertContains(response, 'aria-roledescription="slide"', count=7)
        for position, title in enumerate((
            "Construction materials", "Technical supplies", "Printing &amp; branding",
            "Healthcare supplies", "Education supplies", "Office supplies", "Hospitality supplies",
        ), start=1):
            self.assertContains(response, f'aria-label="{position} of 7: {title}"')
        self.assertContains(response, "js/supply-gallery.js")
        self.assertContains(response, f'href="{reverse("quote")}?service=supply"', count=7)
        for photo in ("construction-supply", "electrical-plumbing", "printing-branding",
                      "medical", "education", "office", "linen"):
            self.assertContains(response, f"images/web/{photo}-420.webp")
            self.assertContains(response, f"images/web/{photo}-800.webp")
        self.assertNotContains(self.client.get(reverse("services")), "js/supply-gallery.js")

    def test_public_shell_restores_metadata_without_deleted_icons(self):
        response = self.client.get(reverse("home"))
        self.assertContains(response, '<link rel="canonical" href="http://testserver/">')
        self.assertContains(response, 'property="og:title"')
        self.assertContains(response, 'property="og:image"')
        self.assertContains(response, 'name="twitter:card" content="summary_large_image"')
        self.assertContains(response, 'application/ld+json')
        self.assertContains(response, '"@type": "LocalBusiness"')
        self.assertContains(response, 'name="theme-color" content="#081e35"')
        for removed in ("favicon-32.png", "apple-touch-icon.png", "fonts.googleapis.com", "fonts.gstatic.com"):
            self.assertNotContains(response, removed)

    def test_500_page_is_self_contained_and_truthful(self):
        html = render_to_string("500.html")
        self.assertIn("#081e35", html)
        self.assertIn("Something went wrong", html)
        self.assertIn(f'href="{reverse("home")}"', html)
        self.assertIn(f'href="{reverse("contact")}"', html)
        self.assertNotIn("#0d6efd", html)
        self.assertNotIn("has been notified", html)
        self.assertNotIn("will look into it", html)

    def test_service_context_survives_the_quote_handoff(self):
        response = self.client.post(reverse("quote"), {
            "intent": "start", "service": "transport", "email": "test@example.com",
        })
        self.assertContains(response, 'name="service" value="transport"')
        self.assertEqual(response.context["form"]["email"].value(), "test@example.com")
        self.assertFalse(Quote.objects.exists())

    def test_valid_quote_is_pending_and_reuses_normalized_customer(self):
        customer = Customer.objects.create(full_name="Existing contact", email="amina@example.com", phone="0700000000")
        data = {**self.quote_data, "status": "approved", "customer": "99999"}
        self.assertRedirects(self.client.post(reverse("quote"), data), reverse("quote"))
        quotation = Quote.objects.get()
        self.assertEqual(quotation.customer, customer)
        self.assertEqual(quotation.status, "pending")
        self.assertEqual(Customer.objects.count(), 1)
        customer.refresh_from_db()
        self.assertEqual(customer.full_name, "Existing contact")

    def test_invalid_weights_show_errors_and_write_nothing(self):
        for weight in ("", "0", "-1", "NaN", "Infinity", "abc", "100000000000000", "1.001"):
            with self.subTest(weight=weight):
                response = self.client.post(reverse("quote"), {**self.quote_data, "weight": weight})
                self.assertEqual(response.status_code, 200)
                self.assertIn("weight", response.context["form"].errors)
                self.assertContains(response, "Amina Namusoke")
                self.assertFalse(Customer.objects.exists())
                self.assertFalse(Quote.objects.exists())

    def test_invalid_quote_contacts_and_missing_cargo_are_rejected(self):
        for field, value in (("email", "invalid"), ("full_name", " "), ("phone", ""), ("phone", "x" * 21), ("cargo_description", "")):
            with self.subTest(field=field):
                response = self.client.post(reverse("quote"), {**self.quote_data, field: value})
                self.assertIn(field, response.context["form"].errors)
                self.assertFalse(Customer.objects.exists())

    def test_quote_failure_rolls_back_new_customer(self):
        with patch("quotations.models.Quote.save", side_effect=IntegrityError("simulated write failure")):
            with self.assertRaises(IntegrityError):
                self.client.post(reverse("quote"), self.quote_data)
        self.assertFalse(Customer.objects.exists())
        self.assertFalse(Quote.objects.exists())

    def test_home_quick_quote_prefills_name_and_email(self):
        response = self.client.get(
            reverse("quote"),
            {"fq_name": "Amina Namusoke", "fq_email": "amina@example.com"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["form"].initial["full_name"], "Amina Namusoke")
        self.assertEqual(response.context["form"].initial["email"], "amina@example.com")

    def test_contact_is_validated_and_preserves_full_name(self):
        self.assertRedirects(self.client.post(reverse("contact"), self.contact_data), reverse("contact"))
        message = ContactMessage.objects.get()
        self.assertEqual(message.name, "Amina Namusoke")
        self.assertEqual(message.email, "amina@example.com")
        for field, value in (("email", "invalid"), ("subject", " "), ("message", ""), ("name", "x" * 256)):
            with self.subTest(field=field):
                response = self.client.post(reverse("contact"), {**self.contact_data, field: value})
                self.assertIn(field, response.context["form"].errors)
        self.assertEqual(ContactMessage.objects.count(), 1)
