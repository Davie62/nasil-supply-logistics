from django.db.migrations.loader import MigrationLoader
from django.test import SimpleTestCase, TestCase

from .audit import log_event
from .models import AuditLog, AuditRecord


class MigrationCompatibilityTests(SimpleTestCase):
    def test_image_validator_migrations_load(self):
        loader = MigrationLoader(None)

        self.assertIn(("accounts", "0004_alter_employeeprofile_profile_photo"), loader.graph.nodes)
        self.assertIn(("organization", "0002_alter_company_logo"), loader.graph.nodes)


class AuditHistoryTests(TestCase):
    def test_legacy_events_are_independent_of_workflow_history(self):
        self.assertEqual(AuditLog._meta.db_table, "core_auditlog")
        original = AuditLog.objects.create(action="legacy", metadata={"number": 27})
        count = AuditRecord.objects.count()
        log_event("preview_check", synthetic=True)
        original.refresh_from_db()
        self.assertEqual(original.metadata, {"number": 27})
        self.assertTrue(AuditLog.objects.filter(action="preview_check", metadata={"synthetic": True}).exists())
        self.assertEqual(AuditRecord.objects.count(), count)
