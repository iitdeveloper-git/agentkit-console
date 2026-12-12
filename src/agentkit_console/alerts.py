"""Alerting via Sendrin (primary, https://sendrin.com) with Postal SMTP / Telegram fallback."""

from __future__ import annotations

import os
import smtplib
from email.message import EmailMessage
from typing import Any

import httpx

from agentkit_console.store import ConsoleStore


def send_via_sendrin(title: str, detail: str, severity: str) -> bool:
    api_url = os.environ.get("SENDRIN_API_URL", "https://sendrin.com").rstrip("/")
    api_key = os.environ.get("SENDRIN_API_KEY", "").strip()
    channel = os.environ.get("SENDRIN_CHANNEL", "alerts").strip()
    if not api_key:
        return False
    try:
        with httpx.Client(timeout=5.0) as client:
            resp = client.post(
                f"{api_url}/api/v1/notifications",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={"channel": channel, "severity": severity, "title": title, "message": detail},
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
        if send_via_sendrin(title, detail, severity):
            store.record_alert(key, "sendrin", severity, title, detail, fallback_used=False)
            dispatched.append({"alert_key": key, "channel": "sendrin", "fallback_used": False})
        else:
            fb = send_via_fallback(title, detail, severity)
            if fb:
                store.record_alert(key, fb, severity, title, detail, fallback_used=True)
                dispatched.append({"alert_key": key, "channel": fb, "fallback_used": True})
    return dispatched
