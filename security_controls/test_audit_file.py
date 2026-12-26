import io
import json
import logging
import tempfile
from contextlib import redirect_stderr
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, TestCase

from customers.models import Customer
from quotations.models import Quote
from .logging import AuditFileHandler, SafeJSONFormatter
from .middleware import RequestGuardMiddleware


class FileTests(SimpleTestCase):
    def test_real_handlers_and_passive_rule(self):
        marker = "NEVER-RECORD-ME"
        path = settings.AUDIT_LOG_FILE
        offset = path.stat().st_size if path.exists() else 0
        try:
            raise ValueError(marker)
        except ValueError:
            logging.getLogger("core.audit").exception(marker)
        logging.getLogger("django.request").warning(marker, extra={"status_code": 503})
        middleware = RequestGuardMiddleware(lambda req: HttpResponse("ok"))
        for ua in ("Cartex/1.0", "ordinary", "ARTEX-AUDIT/1", "CyberStrikeAI/2", "ArtEx/1.0"):
            request = RequestFactory().get("/?secret=" + marker, HTTP_USER_AGENT=ua + marker)
            self.assertEqual(middleware(request).status_code, 200)
        output = path.read_bytes()[offset:].decode()
        self.assertNotIn(marker, output)
        rows = [json.loads(line) for line in output.splitlines()]
        self.assertEqual([r["code"] for r in rows].count("framework_user_agent"), 3)
        self.assertEqual([r["status"] for r in rows if "status" in r], [503])
        self.assertEqual(rows[0]["exception_type"], "ValueError")

    def test_rotation_and_write_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "audit.jsonl"
            handler = AuditFileHandler(path, max_bytes=200, backups=1)
            handler.setFormatter(SafeJSONFormatter())
            record = logging.LogRecord("django", logging.WARNING, "", 1, "private", (), None)
            for _ in range(5):
                handler.handle(record)
            self.assertTrue(Path(str(path)+".1").exists())
            self.assertFalse(Path(str(path)+".2").exists())
            handler.path = path / "invalid"
            error = io.StringIO()
            with redirect_stderr(error):
                handler.handle(record)
            self.assertIn("audit_file_unavailable", error.getvalue())
            self.assertNotIn("private", error.getvalue())


class CommitTests(TestCase):
    def test_only_committed_references(self):
        customer = Customer.objects.create(full_name="Test", email="test@example.com", phone="0700000000")
        fields = dict(customer=customer, pickup_location="A", destination="B", cargo_description="hidden-action", weight=1)
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            with transaction.atomic():
                Quote.objects.create(**fields)
                transaction.set_rollback(True)
            quote = Quote.objects.create(**fields)
            event = quote.audit_records.get()
        self.assertEqual(len(callbacks), 1)
        row = json.loads(settings.AUDIT_LOG_FILE.read_text().splitlines()[-1])
        self.assertEqual(row["record_id"], str(event.pk))
        self.assertNotIn("hidden-action", str(row))
