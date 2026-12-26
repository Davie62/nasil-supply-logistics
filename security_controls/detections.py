"""Passive subset of ThreatDefence waf/signatures.yaml, framework-user-agents.

https://github.com/ThreatDefence/agentic-attack-detections/tree/19e7f5e98dc23261f237b7686ea1fdb6b0b34855
See ThreatDefence.LICENSE. Only the match category leaves this function.
"""
from .events import logger

MARKERS = (
    "artex-readonly/", "artex-pentest/", "artex-audit/", "artex-verify/",
    "artex-spawn/", "artex-enrich/", "artex-worker/", "artex-i21861-canary",
    "artex-canary-", "artex-authorized-pentest", "mozilla/5.0 artex",
    "mozilla/5.0 (artex)", "scopeweaver", "spa-api-recon", "(artex-recon",
    "antifox-enrich/", "hexstrike-http-framework/", "hexstrike-browseragent/",
    "cyberstrikeai-webshell/",
)


def observe_agent(request):
    agent = request.META.get("HTTP_USER_AGENT", "")[:8192]
    lower = agent.lower()
    if (any(marker in lower for marker in MARKERS)
            or "ArtExVerify/1.0" in agent or "ArtEx/1.0" in agent or agent.startswith("CyberStrikeAI/")):
        logger.warning("framework_user_agent", extra={"security_data": {
            "code": "framework_user_agent", "request_id": request.security_request_id,
        }})
