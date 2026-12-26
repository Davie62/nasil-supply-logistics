import json
import logging
import os
import sys
from pathlib import Path
from django.core.files import locks
from datetime import datetime, timezone


class SafeJSONFormatter(logging.Formatter):
    """Only approved metadata; never serialize messages, request bodies or exceptions."""
    def format(self, record):
        allowed = {"code", "level", "actor_id", "target_id", "ip_fingerprint", "request_id", "route", "event_reference"}
        data = {key: value for key, value in getattr(record, "security_data", {}).items() if key in allowed}
        result = {"timestamp": datetime.now(timezone.utc).isoformat(), "logger": record.name,
                  "level": record.levelname, "code": "application_event", **data}
        if not data:
            result = {"timestamp": result["timestamp"], "logger": record.name, "level": record.levelname,
                      "code": "system_event", "line": record.lineno}
            if isinstance(getattr(record, "status_code", None), int):
                result["status"] = record.status_code
            request_id = getattr(getattr(record, "request", None), "security_request_id", None)
            if request_id:
                result["request_id"] = request_id
            if record.name == "nasil.audit" and getattr(record, "audit_model", "") in {"AuditLog", "AuditRecord"}:
                result.update(code="audit_record_created", model=record.audit_model, record_id=record.audit_pk)
        if record.exc_info and record.exc_info[0]:
            result["exception_type"] = record.exc_info[0].__name__
        return json.dumps(result, ensure_ascii=True)


class AuditFileHandler(logging.Handler):
    """Serialize rotation across workers and never print a failed record's payload."""

    def __init__(self, filename, max_bytes=5 * 1024 * 1024, backups=5):
        super().__init__()
        self.path = Path(filename)
        self.max_bytes = max_bytes
        self.backups = backups
        self.failed = False

    def emit(self, record):
        try:
            line = (self.format(record) + "\n").encode("utf-8")
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with self.path.with_suffix(".lock").open("a+b") as guard:
                if not locks.lock(guard, locks.LOCK_EX):
                    raise OSError("Audit lock unavailable")
                try:
                    if self.path.exists() and self.path.stat().st_size + len(line) > self.max_bytes:
                        for i in range(self.backups, 0, -1):
                            src = Path(f"{self.path}.{i-1}") if i > 1 else self.path
                            if src.exists():
                                src.replace(f"{self.path}.{i}")
                    fd = os.open(self.path, os.O_APPEND | os.O_CREAT | os.O_WRONLY | getattr(os, "O_BINARY", 0), 0o600)
                    with os.fdopen(fd, "ab") as stream:
                        stream.write(line)
                finally:
                    locks.unlock(guard)
            self.failed = False
        except Exception:
            if not self.failed and sys.stderr:
                self.failed = True
                print('{"code":"audit_file_unavailable","level":"ERROR"}', file=sys.stderr)
