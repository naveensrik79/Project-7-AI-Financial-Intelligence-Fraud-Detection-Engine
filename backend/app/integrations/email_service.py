"""Email notification service — wraps SMTP and Azure Communication Services."""
from __future__ import annotations
import os, smtplib
from email.message import EmailMessage
from typing import Optional
import structlog

logger = structlog.get_logger(__name__)


async def send_email(
    to_address: str,
    subject: str,
    body: str,
    html_body: Optional[str] = None,
    from_address: Optional[str] = None,
) -> bool:
    """Send email via SMTP. Returns True on success."""
    smtp_host = os.getenv("SMTP_HOST", "localhost")
    smtp_port = int(os.getenv("SMTP_PORT", "1025"))
    smtp_user = os.getenv("SMTP_USER", "")
    smtp_pass = os.getenv("SMTP_PASSWORD", "")
    from_addr = from_address or os.getenv("SMTP_FROM", "noreply@finshield.local")
    try:
        msg = EmailMessage()
        msg["From"] = from_addr
        msg["To"] = to_address
        msg["Subject"] = subject
        msg.set_content(body)
        if html_body:
            msg.add_alternative(html_body, subtype="html")
        with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
            if smtp_user and smtp_pass:
                server.login(smtp_user, smtp_pass)
            server.send_message(msg)
        logger.info("email_sent", to=to_address, subject=subject)
        return True
    except Exception as exc:
        logger.warning("email_failed", to=to_address, error=str(exc))
        return False
