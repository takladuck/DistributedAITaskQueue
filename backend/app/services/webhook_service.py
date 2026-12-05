import hashlib
import hmac
import ipaddress
import json
import logging
import socket
from urllib.parse import urlparse
import httpx
from app.config import settings

log = logging.getLogger(__name__)


def validate_webhook_url(url: str) -> str:
    """Validate callback URL and guard against SSRF to internal/private networks."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Webhook URL must be a valid http:// or https:// URL")

    allowed = {item.strip() for item in settings.WEBHOOK_URLS.split(",") if item.strip()}
    if url.strip() not in allowed or parsed.scheme != "https":
        raise ValueError("Choose an HTTPS callback configured by the operator")

    hostname = parsed.hostname.lower()
    if hostname in ("localhost", "127.0.0.1", "::1", "0.0.0.0") or hostname.endswith(".local"):
        raise ValueError("Webhook URL cannot target local or internal hosts")

    try:
        infos = socket.getaddrinfo(hostname, None)
        for info in infos:
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                raise ValueError("Webhook URL cannot target private or reserved IP addresses")
    except socket.gaierror as exc:
        raise ValueError("Callback hostname could not be resolved") from exc

    return url.strip()


def sign_payload(body: bytes) -> str:
    """Compute HMAC-SHA256 signature for webhook payload verification."""
    digest = hmac.new(
        settings.WEBHOOK_SECRET.encode("utf-8"),
        body,
        hashlib.sha256,
    ).hexdigest()
    return f"sha256={digest}"


async def send_webhook(webhook_url: str, payload: dict) -> bool:
    """Deliver signed webhook notification asynchronously without raising on transient failure."""
    try:
        validate_webhook_url(webhook_url)
    except ValueError as exc:
        log.warning(f"Blocked unsafe webhook URL {webhook_url}: {exc}")
        return False

    body = json.dumps(payload, default=str).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "X-Webhook-Signature": sign_payload(body),
        "User-Agent": "DistributedAITaskQueue-Webhook/1.0",
    }

    async with httpx.AsyncClient(timeout=5.0) as client:
        for attempt in range(2):
            try:
                res = await client.post(webhook_url, content=body, headers=headers)
                if 200 <= res.status_code < 300:
                    return True
                log.warning(f"Webhook returned {res.status_code} (attempt {attempt + 1})")
            except Exception as exc:
                log.warning(f"Webhook delivery failed (attempt {attempt + 1}): {exc}")
    return False
