"""Alerting via Sendrin (primary, https://sendrin.com) with Postal SMTP / Telegram fallback."""

from __future__ import annotations

import os
import smtplib
from email.message import EmailMessage
from typing import Any

import httpx

from agentkit_console.store import ConsoleStore


def _sendrin_recipient(channel: str) -> dict[str, str]:
    if channel in {"sms", "whatsapp"}:
        phone = os.environ.get("SENDRIN_RECIPIENT_PHONE", "").strip()
        if phone:
            return {"phone": phone}
    if channel == "in_app":
        uid = os.environ.get("SENDRIN_RECIPIENT_USER_ID", "").strip()
        if uid:
            return {"user_id": uid}
    email = os.environ.get("SENDRIN_RECIPIENT_EMAIL", "").strip() or os.environ.get("ALERT_EMAIL_TO", "").strip()
    return {"email": email} if email else {}


def send_via_sendrin(title: str, detail: str, severity: str, *, idempotency_key: str = "") -> bool:
    api_url = os.environ.get("SENDRIN_API_URL", "https://api.sendrin.com").rstrip("/")
    api_key = os.environ.get("SENDRIN_API_KEY", "").strip()
    channel = os.environ.get("SENDRIN_CHANNEL", "email").strip()
    event_key = os.environ.get("SENDRIN_EVENT_KEY", "agentkit.alert").strip()
    recipient = _sendrin_recipient(channel)
    if not api_key or not recipient:
        return False
    idem = idempotency_key or f"agentkit-{abs(hash((title, detail, severity)))}"
    try:
        with httpx.Client(timeout=5.0) as client:
            resp = client.post(
                f"{api_url}/api/v1/notifications",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Idempotency-Key": idem,
                    "Content-Type": "application/json",
                },
                json={
                    "event_key": event_key,
                    "channel": channel,
                    "recipient": recipient,
                    "data": {
                        "severity": severity,
                        "title": title,
                        "message": detail,
                        "source": "agentkit-console",
                    },
                },
            )
            return 200 <= resp.status_code < 300
    except Exception:
        return False


def send_via_fallback(title: str, detail: str, severity: str) -> str | None:
    webhook = os.environ.get("DEPLOYKIT_NOTIFY_URL", "").strip()
    if webhook:
        try:
            with httpx.Client(timeout=5.0) as client:
                resp = client.post(webhook, json={"severity": severity, "title": title, "text": detail})
                if 200 <= resp.status_code < 300:
                    return "deploykit"
        except Exception:
            pass

    smtp_host = os.environ.get("SMTP_HOST", "").strip()
    smtp_to = os.environ.get("ALERT_EMAIL_TO", "").strip()
    if smtp_host and smtp_to:
        try:
            msg = EmailMessage()
            msg["Subject"] = f"[AgentKit Console][{severity.upper()}] {title}"
            msg["From"] = os.environ.get("ALERT_EMAIL_FROM", "alerts@iitdeveloper.com")
            msg["To"] = smtp_to
            msg.set_content(detail)
            port = int(os.environ.get("SMTP_PORT", "587"))
            with smtplib.SMTP(smtp_host, port, timeout=5) as smtp:
                user = os.environ.get("SMTP_USER", "").strip()
                pw = os.environ.get("SMTP_PASS", "").strip()
                if user and pw:
                    smtp.starttls()
                    smtp.login(user, pw)
                smtp.send_message(msg)
            return "postal-smtp"
        except Exception:
            pass
    return None


def dispatch_alerts(store: ConsoleStore, *, cooldown_minutes: int = 60) -> list[dict[str, Any]]:
    snap = store.build_server_snapshot()
    dispatched: list[dict[str, Any]] = []
    for alert in snap.get("alerts", []):
        key = str(alert.get("id") or alert.get("title"))
        if not store.should_send_alert(key, cooldown_minutes=cooldown_minutes):
            continue
        title = str(alert.get("title") or "AgentKit Alert")
        detail = str(alert.get("detail") or "")
        severity = str(alert.get("severity") or "warning")
        if send_via_sendrin(title, detail, severity, idempotency_key=f"agentkit-{key}"):
            store.record_alert(key, "sendrin", severity, title, detail, fallback_used=False)
            dispatched.append({"alert_key": key, "channel": "sendrin", "fallback_used": False})
        else:
            fb = send_via_fallback(title, detail, severity)
            if fb:
                store.record_alert(key, fb, severity, title, detail, fallback_used=True)
                dispatched.append({"alert_key": key, "channel": fb, "fallback_used": True})
    return dispatched
