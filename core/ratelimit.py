from django.conf import settings


def client_ip(request):
    """Return the client IP, trusting proxy headers only when configured."""
    if request is None:
        return None

    if getattr(settings, "TRUST_PROXY_HEADERS", False):
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
        if forwarded:
            return forwarded.split(",")[0].strip()

    return request.META.get("REMOTE_ADDR")
