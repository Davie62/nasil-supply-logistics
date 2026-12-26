import logging

from .models import AuditLog
from .ratelimit import client_ip

logger = logging.getLogger(__name__)


def log_event(action, request=None, user=None, **metadata):
    """Write an audit event without allowing logging failures to break a request."""
    if request is not None and user is None:
        request_user = getattr(request, "user", None)
        if request_user is not None and request_user.is_authenticated:
            user = request_user

    if user is not None and not getattr(user, "is_authenticated", False):
        user = None

    try:
        AuditLog.objects.create(
            user=user,
            action=action,
            ip_address=client_ip(request) if request is not None else None,
            metadata=metadata,
        )
    except Exception:
        logger.exception("Unable to write audit event %s", action)
