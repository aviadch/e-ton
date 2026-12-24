"""Separate, explicit handoff of an archived edition."""

import getpass
import json
import os
import smtplib
import ssl
import subprocess
import sys
import webbrowser
from contextlib import contextmanager
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import parseaddr
from pathlib import Path
from tempfile import NamedTemporaryFile

UPLOAD = "https://www.amazon.com/sendtokindle"
AMAZON_SETTINGS_URL = "https://www.amazon.com/mycd"
KEYCHAIN_SERVICE = "org.eton.smtp"
SECURITY_MODES = ("auto", "ssl", "starttls")

_GMAIL_PRESET = {
    "provider": "Gmail",
    "smtp_host": "smtp.gmail.com",
    "port": 465,
    "security": "ssl",
    "app_password_url": "https://myaccount.google.com/apppasswords",
    "app_password_steps": (
        "Turn on 2-Step Verification in your Google Account, then open "
        "https://myaccount.google.com/apppasswords, create an App Password "
        "named 'E-Ton', and paste the 16-character code (not your regular Gmail password)."
    ),
}
_ICLOUD_PRESET = {
    "provider": "iCloud Mail",
    "smtp_host": "smtp.mail.me.com",
    "port": 587,
    "security": "starttls",
    "app_password_url": "https://account.apple.com",
    "app_password_steps": (
        "Open https://account.apple.com -> Sign-In and Security -> App-Specific Passwords, "
        "generate a password for 'E-Ton', and paste it (not your regular Apple Account password)."
    ),
}
_FASTMAIL_PRESET = {
    "provider": "Fastmail",
    "smtp_host": "smtp.fastmail.com",
    "port": 465,
    "security": "ssl",
    "app_password_url": "https://app.fastmail.com/settings/security/apps",
    "app_password_steps": (
        "Open https://app.fastmail.com/settings/security/apps -> New app password, "
        "enable SMTP access, and paste the generated password."
    ),
}
_OUTLOOK_PRESET = {
    "provider": "Outlook",
    "smtp_host": "smtp-mail.outlook.com",
    "port": 587,
    "security": "starttls",
    "app_password_url": "https://account.live.com/proofs/manage/additional",
    "app_password_steps": (
        "Note: Microsoft restricts basic SMTP passwords on many personal Outlook accounts; "
        "Gmail, iCloud Mail or Fastmail are usually more reliable for SMTP. "
        "If your account supports App Passwords, create one at "
        "https://account.live.com/proofs/manage/additional."
    ),
}

PROVIDER_PRESETS = {
    "gmail.com": _GMAIL_PRESET,
    "googlemail.com": _GMAIL_PRESET,
    "icloud.com": _ICLOUD_PRESET,
    "me.com": _ICLOUD_PRESET,
    "mac.com": _ICLOUD_PRESET,
    "fastmail.com": _FASTMAIL_PRESET,
    "fastmail.fm": _FASTMAIL_PRESET,
    "outlook.com": _OUTLOOK_PRESET,
    "hotmail.com": _OUTLOOK_PRESET,
    "live.com": _OUTLOOK_PRESET,
}


def _clean_token(value, label):
    if (
        not isinstance(value, str)
        or not value
        or any(c.isspace() or ord(c) < 32 or c in {'"', "'", "\\"} for c in value)
    ):
        raise ValueError(f"Invalid {label}")
    return value


def _validate_address(addr):
    if (
        not isinstance(addr, str)
        or parseaddr(addr)[1] != addr
        or "@" not in addr
        or any(c.isspace() or ord(c) < 32 or c in {'"', "'", "\\"} for c in addr)
    ):
        raise ValueError("Invalid email address")
    return addr


def validate_email_settings(settings):
    sender, kindle, host = (settings[k] for k in ("sender", "kindle", "smtp_host"))
    _validate_address(sender)
    _validate_address(kindle)
    if not kindle.lower().endswith("@kindle.com"):
        raise ValueError("Expected a Kindle address ending in @kindle.com")
    _clean_token(host, "SMTP host")
    port = settings.get("port", 465)
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError("SMTP port must be between 1 and 65535")
    security = settings.get("security", "auto")
    if security not in SECURITY_MODES:
        raise ValueError("SMTP security must be auto, ssl or starttls")
    username = _clean_token(settings.get("username", sender), "SMTP username")
    return sender, kindle, host, port, security, username


def use_starttls(port, security):
    if security == "starttls":
        return True
    if security == "ssl":
        return False
    return port == 587


@contextmanager
def _open_smtp(host, port, security):
    context = ssl.create_default_context()
    if use_starttls(port, security):
        with smtplib.SMTP(host, port, timeout=30) as smtp:
            smtp.ehlo()
            smtp.starttls(context=context)
            smtp.ehlo()
            yield smtp
    else:
        with smtplib.SMTP_SSL(host, port, context=context, timeout=30) as smtp:
            yield smtp


def keychain_account(settings):
    _, _, host, _, _, username = validate_email_settings(settings)
    return f"{username}@{host}"


def read_keychain_password(settings):
    if sys.platform != "darwin":
        return None
    account = keychain_account(settings)
    result = subprocess.run(
        [
            "/usr/bin/security",
            "find-generic-password",
            "-s",
            KEYCHAIN_SERVICE,
            "-a",
            account,
            "-w",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return None
    secret = result.stdout.rstrip("\r\n")
    return secret or None


def resolve_password(settings):
    password = os.environ.get("ETON_SMTP_PASSWORD")
    if password:
        return password
    password = read_keychain_password(settings)
    if password:
        return password
    if sys.platform == "darwin":
        raise ValueError(
            "Set ETON_SMTP_PASSWORD or store it in macOS Keychain with: "
            "python -m eton deliver --set-password"
        )
    raise ValueError("Set ETON_SMTP_PASSWORD in the local environment")


def has_password(settings):
    return bool(
        os.environ.get("ETON_SMTP_PASSWORD") or read_keychain_password(settings)
    )


def store_password(settings, password, *, replace=True):
    if sys.platform != "darwin":
        raise ValueError(
            "Keychain storage is currently supported on macOS. Set ETON_SMTP_PASSWORD instead."
        )
    if not isinstance(password, str) or not password or "\n" in password or "\r" in password:
        raise ValueError("Password must be a non-empty single line")
    account = keychain_account(settings)
    # Feed hex bytes over stdin to security -i so the secret never appears in argv.
    update = "-U " if replace else ""
    command = (
        f'add-generic-password {update}-s "{KEYCHAIN_SERVICE}" '
        f'-a "{account}" -T "/usr/bin/security" -X {password.encode("utf-8").hex()}\n'
    )
    result = subprocess.run(
        ["/usr/bin/security", "-i"],
        input=command,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip() or "unknown error"
        raise ValueError(f"Could not store SMTP password in macOS Keychain: {detail}")
    return account


def delete_password(settings):
    if sys.platform != "darwin":
        raise ValueError("Keychain storage is currently supported on macOS.")
    account = keychain_account(settings)
    result = subprocess.run(
        [
            "/usr/bin/security",
            "delete-generic-password",
            "-s",
            KEYCHAIN_SERVICE,
            "-a",
            account,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode == 0:
        return True
    if result.returncode == 44:
        return False
    detail = (result.stderr or result.stdout).strip() or "unknown error"
    raise ValueError(f"Could not remove SMTP password from macOS Keychain: {detail}")


def preset_for(sender):
    if isinstance(sender, str) and "@" in sender:
        return PROVIDER_PRESETS.get(sender.rsplit("@", 1)[1].lower())
    return None


def auth_error_hint(settings):
    preset = preset_for(settings.get("sender", ""))
    host = settings.get("smtp_host", "your SMTP server")
    if preset:
        return (
            f"{preset['provider']} rejected the SMTP login for {host}. "
            f"{preset['app_password_steps']}"
        )
    return (
        f"SMTP login rejected by {host}. Check your SMTP username, password/app password, "
        "and whether your provider requires an app-specific password."
    )


def onboarding_guide():
    return (
        "Automated Send-to-Kindle Setup Guide\n"
        "====================================\n\n"
        "1. Approve your sender email in Amazon (one-time)\n"
        f"   - Open: {AMAZON_SETTINGS_URL}\n"
        "   - Go to: Preferences -> Personal Document Settings\n"
        "   - Note your Send-to-Kindle E-Mail address (ends in @kindle.com)\n"
        "   - Under 'Approved Personal Document E-mail List', click\n"
        "     'Add a new approved e-mail address' and add the email you will send from.\n"
        "     (Amazon silently drops emails from unapproved addresses.)\n\n"
        "2. Create an Email App Password (one-time)\n"
        "   Regular account passwords are usually rejected by SMTP servers.\n"
        f"   - Gmail:    {_GMAIL_PRESET['app_password_url']}\n"
        "               (Requires 2-Step Verification ON; create one named 'E-Ton')\n"
        f"   - iCloud:   {_ICLOUD_PRESET['app_password_url']}\n"
        "               (Sign-In and Security -> App-Specific Passwords)\n"
        f"   - Fastmail: {_FASTMAIL_PRESET['app_password_url']}\n"
        "               (New app password with SMTP access)\n"
        "   - Custom:   Have your SMTP host, port (465 SSL or 587 STARTTLS), and password ready.\n\n"
        "3. Run the guided setup wizard\n"
        "   .venv/bin/python -m eton deliver --setup\n\n"
        "   The wizard saves your email settings to ~/.e-ton/profile.json, stores the\n"
        "   App Password in macOS Keychain (never in config files), verifies SMTP login,\n"
        "   and can install a macOS LaunchAgent schedule that runs automatically even\n"
        "   after your Mac wakes from sleep."
    )


def configure_email(
    profile_path,
    *,
    sender,
    kindle,
    smtp_host=None,
    port=None,
    username=None,
    security=None,
):
    profile_path = Path(profile_path)
    data = json.loads(profile_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise TypeError("Expected a JSON profile object")
    preset = preset_for(sender) or {}
    resolved_host = smtp_host or preset.get("smtp_host")
    if not resolved_host:
        raise ValueError(
            "Specify --smtp-host for this sender domain (known presets: Gmail, iCloud, Fastmail, Outlook)"
        )
    resolved_port = port if port is not None else preset.get("port", 465)
    resolved_security = security or (
        "starttls" if resolved_port == 587 else preset.get("security", "ssl")
    )
    delivery = {
        "mode": "email",
        "sender": sender,
        "kindle": kindle,
        "smtp_host": resolved_host,
        "port": resolved_port,
        "security": resolved_security,
    }
    if username and username != sender:
        delivery["username"] = username
    validate_email_settings(delivery)
    data["delivery"] = delivery
    with NamedTemporaryFile(
        "w", dir=profile_path.parent, encoding="utf-8", delete=False, prefix=".profile-"
    ) as tmp:
        tmp_path = Path(tmp.name)
        json.dump(data, tmp, indent=2, ensure_ascii=False)
        tmp.write("\n")
    os.chmod(tmp_path, 0o600)
    tmp_path.replace(profile_path)
    return delivery


def _prompt_yes_no(prompt, *, default=False, input_fn=input):
    suffix = " [Y/n]: " if default else " [y/N]: "
    raw = input_fn(prompt + suffix).strip().lower()
    if not raw:
        return default
    return raw in ("y", "yes")


def _prompt_value(prompt, validator, *, default=None, input_fn=input, print_fn=print):
    label = f"{prompt} [{default}]: " if default is not None else f"{prompt}: "
    while True:
        raw = input_fn(label).strip()
        value = raw if raw else (default or "")
        try:
            return validator(value)
        except ValueError as exc:
            print_fn(f"  {exc}. Please try again.")


def interactive_setup(
    profile_path,
    *,
    sender=None,
    kindle=None,
    smtp_host=None,
    port=None,
    username=None,
    security=None,
    input_fn=input,
    getpass_fn=getpass.getpass,
    print_fn=print,
    open_url=webbrowser.open,
    schedule_install_fn=None,
):
    profile_path = Path(profile_path)
    existing = json.loads(profile_path.read_text(encoding="utf-8")).get("delivery", {})
    default_sender = sender or (
        existing.get("sender") if existing.get("mode") == "email" else None
    )
    default_kindle = kindle or (
        existing.get("kindle") if existing.get("mode") == "email" else None
    )

    print_fn("\nE-Ton · Guided Send-to-Kindle Setup")
    print_fn("===================================")
    print_fn("\nStep 1 of 4 · Amazon Kindle settings (one-time)")
    print_fn(f"  1. Open {AMAZON_SETTINGS_URL}")
    print_fn("  2. Go to: Preferences -> Personal Document Settings")
    print_fn("  3. Copy your Send-to-Kindle email (ends in @kindle.com)")
    print_fn("  4. Under 'Approved Personal Document E-mail List', add your sender email.")
    if _prompt_yes_no(
        f"Open {AMAZON_SETTINGS_URL} in your browser now?",
        default=False,
        input_fn=input_fn,
    ):
        open_url(AMAZON_SETTINGS_URL)

    chosen_sender = (
        _validate_address(sender)
        if sender
        else _prompt_value(
            "Approved sender email (e.g. you@gmail.com)",
            _validate_address,
            default=default_sender,
            input_fn=input_fn,
            print_fn=print_fn,
        )
    )

    def _check_kindle(addr):
        _validate_address(addr)
        if not addr.lower().endswith("@kindle.com"):
            raise ValueError("Kindle address must end with @kindle.com")
        return addr

    chosen_kindle = (
        _check_kindle(kindle)
        if kindle
        else _prompt_value(
            "Kindle email address (...@kindle.com)",
            _check_kindle,
            default=default_kindle,
            input_fn=input_fn,
            print_fn=print_fn,
        )
    )

    preset = preset_for(chosen_sender)
    chosen_host = smtp_host
    chosen_port = port
    chosen_security = security
    chosen_username = username

    if preset and not chosen_host:
        chosen_host = preset["smtp_host"]
        chosen_port = chosen_port if chosen_port is not None else preset["port"]
        chosen_security = chosen_security or preset["security"]
        proto = "STARTTLS" if use_starttls(chosen_port, chosen_security) else "SSL"
        print_fn(
            f"  Detected {preset['provider']} SMTP: {chosen_host}:{chosen_port} ({proto})"
        )
    elif not chosen_host:
        print_fn("  Custom email domain detected. Enter your provider's SMTP settings:")
        chosen_host = _prompt_value(
            "SMTP host (e.g. smtp.example.org)",
            lambda v: _clean_token(v, "SMTP host"),
            default=existing.get("smtp_host"),
            input_fn=input_fn,
            print_fn=print_fn,
        )
        if chosen_port is None:
            def _check_port(v):
                num = int(v)
                if not 1 <= num <= 65535:
                    raise ValueError("Port must be between 1 and 65535")
                return num

            chosen_port = _prompt_value(
                "SMTP port (465 for SSL, 587 for STARTTLS)",
                _check_port,
                default=str(existing.get("port", 465)),
                input_fn=input_fn,
                print_fn=print_fn,
            )
        if not chosen_security:
            default_sec = "starttls" if chosen_port == 587 else "ssl"

            def _check_sec(v):
                if v.lower() not in SECURITY_MODES:
                    raise ValueError("Enter ssl, starttls, or auto")
                return v.lower()

            chosen_security = _prompt_value(
                "SMTP security (ssl or starttls)",
                _check_sec,
                default=default_sec,
                input_fn=input_fn,
                print_fn=print_fn,
            )
        if chosen_username is None:
            raw_user = input_fn(
                f"SMTP login username [{chosen_sender}]: "
            ).strip()
            chosen_username = raw_user or chosen_sender

    updated = configure_email(
        profile_path,
        sender=chosen_sender,
        kindle=chosen_kindle,
        smtp_host=chosen_host,
        port=chosen_port,
        username=chosen_username,
        security=chosen_security,
    )

    print_fn("\nStep 2 of 4 · Email App Password")
    if preset:
        print_fn(f"  {preset['app_password_steps']}")
        if _prompt_yes_no(
            f"Open {preset['app_password_url']} in your browser now?",
            default=False,
            input_fn=input_fn,
        ):
            open_url(preset["app_password_url"])
    else:
        print_fn(
            "  Use an app-specific SMTP password if your email provider requires 2FA."
        )

    password_ready = False
    if sys.platform == "darwin":
        while True:
            secret = getpass_fn(
                "Paste SMTP App Password (hidden, saved to macOS Keychain; Enter to skip): "
            ).strip()
            if not secret:
                print_fn(
                    "  Skipped password for now. Run `.venv/bin/python -m eton deliver --set-password` later."
                )
                break
            account = store_password(updated, secret)
            print_fn(f"  Saved password to macOS Keychain ({account}).")
            print_fn("\nStep 3 of 4 · Testing SMTP connection")
            try:
                print_fn("  " + test_connection(updated))
                password_ready = True
                break
            except (ValueError, OSError, smtplib.SMTPException) as exc:
                print_fn(f"  Connection test failed: {exc}")
                if not _prompt_yes_no(
                    "Re-enter the App Password and try again?",
                    default=True,
                    input_fn=input_fn,
                ):
                    break
    else:
        print_fn(
            "  On this OS, export ETON_SMTP_PASSWORD in your environment (never commit it to files)."
        )
        if os.environ.get("ETON_SMTP_PASSWORD"):
            print_fn("\nStep 3 of 4 · Testing SMTP connection")
            print_fn("  " + test_connection(updated))
            password_ready = True

    if sys.platform == "darwin" and schedule_install_fn is not None and password_ready:
        print_fn("\nStep 4 of 4 · Automatic daily schedule (macOS LaunchAgent)")
        print_fn(
            "  Uses macOS launchd so missed morning editions run automatically when your Mac wakes."
        )
        if _prompt_yes_no(
            "Install automatic scheduled delivery on this Mac now?",
            default=True,
            input_fn=input_fn,
        ):
            while True:
                chosen_time = input_fn("Delivery time in 24h local time [07:00]: ").strip() or "07:00"
                chosen_days = (
                    input_fn(
                        "Days (daily, sun-thu, sun-fri, weekdays, or e.g. sun,tue,thu) [daily]: "
                    ).strip()
                    or "daily"
                )
                try:
                    summary = schedule_install_fn(chosen_time, chosen_days)
                    print_fn("")
                    print_fn(summary)
                    break
                except ValueError as exc:
                    print_fn(f"  {exc}. Please try again.")
        else:
            print_fn(
                "  You can enable scheduling anytime with:\n"
                "    .venv/bin/python -m eton schedule install --time 07:00 --days daily --deliver"
            )
    elif sys.platform == "darwin":
        print_fn(
            "\nNext step once your password is verified:\n"
            "  .venv/bin/python -m eton schedule install --time 07:00 --days daily --deliver"
        )

    print_fn(
        "\nDone! To send today's edition now (or build + send immediately), run:\n"
        "  .venv/bin/python -m eton schedule run --deliver"
    )
    return updated


def test_connection(settings, *, password=None):
    if settings.get("mode") != "email":
        raise ValueError(
            "Delivery mode is not set to email. Run: python -m eton deliver --setup"
        )
    _, _, host, port, security, username = validate_email_settings(settings)
    if password is None:
        password = resolve_password(settings)
    with _open_smtp(host, port, security) as smtp:
        try:
            smtp.login(username, password)
        except smtplib.SMTPAuthenticationError as exc:
            raise ValueError(auth_error_hint(settings)) from exc
        smtp.noop()
    proto = "STARTTLS" if use_starttls(port, security) else "SSL"
    return f"SMTP login succeeded ({host}:{port}, {proto})."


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
    sender, kindle, host, port, security, username = validate_email_settings(settings)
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
    password = resolve_password(settings)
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
    with _open_smtp(host, port, security) as smtp:
        try:
            smtp.login(username, password)
        except smtplib.SMTPAuthenticationError as exc:
            raise ValueError(auth_error_hint(settings)) from exc
        with pending.open("x") as lock:
            lock.write(datetime.now(UTC).isoformat())
        if receipt.exists():
            pending.unlink()
            raise ValueError("SMTP already accepted this issue")
        smtp.send_message(message)
        pending.replace(receipt)
    return "SMTP accepted the email. Kindle import is unconfirmed."
