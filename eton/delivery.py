"""Separate, explicit handoff of an archived edition."""

import os
import smtplib
import ssl
import webbrowser
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import parseaddr

UPLOAD = "https://www.amazon.com/sendtokindle"


def send(path, settings, confirm):
    if not path.is_file():
        raise ValueError("No EPUB for this issue. Build it first.")
    mode = settings.get("mode", "local")
    if mode == "local":
        return str(path)
    if mode == "manual":
        if confirm and not webbrowser.open(UPLOAD):
            raise ValueError(f"Open {UPLOAD} and choose {path}")
        return f"Upload {path} at {UPLOAD}"
    sender, kindle, host = (settings[k] for k in ("sender", "kindle", "smtp_host"))
    for addr in (sender, kindle):
        if (
            parseaddr(addr)[1] != addr
            or "@" not in addr
            or any(c.isspace() for c in addr)
        ):
            raise ValueError("Invalid email address")
    if not kindle.lower().endswith("@kindle.com"):
        raise ValueError("Expected a Kindle address ending in @kindle.com")
    receipt = path.with_suffix(".sent")
    pending = path.with_suffix(".sending")
    if receipt.exists():
        raise ValueError("SMTP already accepted this issue")
    if pending.exists():
        raise ValueError(
            "Delivery uncertain. Check your inbox before clearing the .sending marker."
        )
    if not confirm:
        return f"Dry run. Would email {path.name} to the configured Kindle."
    password = os.environ.get("ETON_SMTP_PASSWORD")
    if not password:
        raise ValueError("Set ETON_SMTP_PASSWORD in the local environment")
    filename = f"E-Ton-{path.parent.name}.epub"
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = (
        sender,
        kindle,
        filename.removesuffix(".epub"),
    )
    message.set_content("E-Ton")
    message.add_attachment(
        path.read_bytes(),
        maintype="application",
        subtype="epub+zip",
        filename=filename,
    )
    with smtplib.SMTP_SSL(
        host,
        settings.get("port", 465),
        context=ssl.create_default_context(),
        timeout=30,
    ) as smtp:
        smtp.login(settings.get("username", sender), password)
        with pending.open("x") as lock:
            lock.write(datetime.now(UTC).isoformat())
        if receipt.exists():
            pending.unlink()
            raise ValueError("SMTP already accepted this issue")
        smtp.send_message(message)
        pending.replace(receipt)
    return "SMTP accepted the email. Kindle import is unconfirmed."
