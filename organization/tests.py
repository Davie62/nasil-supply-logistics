"""Company profile editing and seller identity on commercial PDFs."""
from io import BytesIO
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from pypdf import PdfReader

from core.test_commercial_fixtures import CommercialFixtureMixin
from customer_services.views import invoice_pdf_response
from operations.exports import export_pdf
from operations.models import OperationsEvent
from payments.services import issue_invoice
from quotations.exports import quotation_pdf_response

from .models import Company
from .services import save_company


def pdf_text(response):
    return "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(response.content)).pages)


class CompanyProfileTests(CommercialFixtureMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.company = Company.objects.get()
        self.company_url = reverse("organization:companies_detail", args=[self.company.pk])

    def test_profile_requires_permission(self):
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(reverse("organization:companies_list")).status_code, 403)
        self.assertEqual(self.client.get(self.company_url).status_code, 403)

    def test_view_only_user_sees_no_edit_action(self):
        viewer = get_user_model().objects.create_user(username="company-viewer", email="company-viewer@example.com", is_staff=True)
        viewer.user_permissions.add(Permission.objects.get(content_type__app_label="organization", codename="view_company"))
        self.client.force_login(viewer)
        self.assertEqual(self.client.get(self.company_url).status_code, 200)
        self.assertNotContains(self.client.get(self.company_url), "Edit record")
        self.assertEqual(self.client.get(self.company_url + "edit/").status_code, 403)

    def test_save_records_before_and_after(self):
        save_company(
            actor=self.approver, record_id=self.company.pk, expected_version=str(self.company.updated_at),
            data={"tin": "TIN-UPDATED", "address": "Plot 9 New Road"},
        )
        audit = OperationsEvent.objects.get(entity_type="company", action="company_saved")
        self.assertEqual(audit.details["before"]["tin"], "COM-QA")
        self.assertEqual(audit.details["after"]["tin"], "TIN-UPDATED")
        self.assertEqual(Company.objects.get(pk=self.company.pk).address, "Plot 9 New Road")

    def test_stale_update_is_rejected(self):
        with self.assertRaises(ValidationError):
            save_company(actor=self.approver, record_id=self.company.pk,
                         expected_version="2000-01-01 00:00:00+00:00", data={"phone": "0"})

    def test_administrator_can_update_through_the_screen(self):
        self.client.force_login(self.approver)
        response = self.client.post(reverse("organization:companies_edit", args=[self.company.pk]), {
            "name": self.company.name, "registration_number": self.company.registration_number,
            "tin": self.company.tin, "email": self.company.email, "phone": "+256700999888",
            "website": "", "address": self.company.address, "is_active": "on",
            "expected_version": str(self.company.updated_at),
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Company.objects.get(pk=self.company.pk).phone, "+256700999888")

    def test_quotation_and_invoice_show_seller_identity(self):
        seller = {"name": "Identity Seller Ltd", "registration_number": "REG-554433",
                  "tin": "TIN-998877", "address": "Plot 12 Identity Road, Kampala",
                  "phone": "+256700111222", "email": "billing@identity.example"}
        save_company(actor=self.approver, record_id=self.company.pk,
                     expected_version=str(self.company.updated_at), data=seller)

        quote_text = pdf_text(quotation_pdf_response(self.quote, uuid4()))
        invoice = issue_invoice(actor=self.approver, quote_id=self.quote.pk, due_date=timezone.localdate())
        invoice_text = pdf_text(invoice_pdf_response(invoice, self.approver))

        for text in (quote_text, invoice_text):
            self.assertIn("Identity Seller Ltd", text)
            self.assertIn("TIN: TIN-998877", text)
            self.assertIn("Registration: REG-554433", text)
            self.assertIn("Plot 12 Identity Road, Kampala", text)

    def test_pdf_without_a_company_keeps_the_static_identity(self):
        response = export_pdf(title="Statement", columns=["Item"], rows=[("Value",)], reference=uuid4())
        self.assertIn("NASIL Supply & Logistics", pdf_text(response))
