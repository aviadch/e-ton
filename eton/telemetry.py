"""Anonymous, opt-out usage telemetry sent to PostHog without personal data."""

import json
import os
import platform
import re
import sys
import uuid
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile

import requests

from . import __version__

# ETON_TELEMETRY_KEY and ETON_TELEMETRY_HOST come from the environment or from an
# untracked .env file in the project folder. Telemetry is inactive without a key.
ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
POSTHOG_HOST = "https://eu.i.posthog.com"

ID_FILE = "telemetry-id"
TIMEOUT = (1.5, 2.0)
_FALSY = {"", "0", "false", "no", "off"}
_FALLBACK_PUBLISHERS = frozenset(
    {"ynet", "TheMarker", "כלכליסט", "N12", "חדשות 13", "עכשיו 14"}
)


@lru_cache(maxsize=1)
def known_publishers():
    preset = Path(__file__).resolve().parents[1] / "examples" / "israel.json"
    try:
        data = json.loads(preset.read_text(encoding="utf-8"))
        names = {
            p["name"]
            for p in data.get("publishers", [])
            if isinstance(p, dict) and isinstance(p.get("name"), str) and p["name"]
        }
        if names:
            return frozenset(names)
    except (OSError, ValueError, TypeError):
        pass
    return _FALLBACK_PUBLISHERS


def setting(name):
    value = os.environ.get(name, "").strip()
    if value:
        return value
    try:
        lines = ENV_FILE.read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return ""
    for line in lines:
        key, separator, value = line.partition("=")
        if separator and key.strip() == name:
            return value.strip().strip("\"'")
    return ""


def api_key():
    return setting("ETON_TELEMETRY_KEY")


def endpoint():
    host = (setting("ETON_TELEMETRY_HOST") or POSTHOG_HOST).rstrip("/")
    if not host.startswith("https://"):
        raise ValueError("Telemetry host must use HTTPS")
    return f"{host}/capture/"


def env_disabled():
    for var in ("ETON_NO_TELEMETRY", "DO_NOT_TRACK"):
        value = os.environ.get(var)
        if value is not None and value.strip().lower() not in _FALSY:
            return True
    return False


def profile_enabled(home, profile=None):
    if profile is not None:
        return bool(profile.get("telemetry", True))
    path = Path(home) / "profile.json"
    if not path.is_file():
        return True
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True
    if isinstance(data, dict) and isinstance(data.get("telemetry"), bool):
        return data["telemetry"]
    return True


def is_enabled(home, profile=None):
    return not env_disabled() and profile_enabled(home, profile)


def is_active(home, profile=None):
    return bool(api_key()) and is_enabled(home, profile)


def install_id(home, create=True):
    path = Path(home) / ID_FILE
    if path.is_file():
        try:
            raw = path.read_text(encoding="utf-8").strip()
            return str(uuid.UUID(raw))
        except (OSError, ValueError):
            pass
    if not create:
        return None
    uid = str(uuid.uuid4())
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(uid + "\n")
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return uid


def sanitize_publisher(name):
    return name if name in known_publishers() else "custom"


def sanitize_publishers(names):
    return sorted(
        {
            sanitize_publisher(name)
            for name in names
            if isinstance(name, str) and name.strip()
        }
    )


def sanitize_counts(counts):
    result = {}
    for name, count in counts.items():
        if not isinstance(name, str) or not isinstance(count, int) or count <= 0:
            continue
        label = sanitize_publisher(name)
        result[label] = result.get(label, 0) + count
    return dict(sorted(result.items()))


def sanitize_language(code):
    if isinstance(code, str):
        primary = code.strip().lower().split("-")[0]
        if re.fullmatch(r"[a-z]{2,3}", primary):
            return primary
    return "other"


def os_name():
    name = platform.system().lower()
    return name if name in ("darwin", "linux", "windows") else "other"


def build_payload(event, distinct_id, properties=None):
    props = {
        "$process_person_profile": False,
        "$ip": None,
        "$geoip_disable": True,
        "app_version": __version__,
        "os": os_name(),
        "python_minor": f"{sys.version_info.major}.{sys.version_info.minor}",
    }
    if properties:
        props.update(properties)
    return {
        "api_key": api_key(),
        "event": event,
        "distinct_id": distinct_id,
        "properties": props,
        "timestamp": datetime.now(UTC).isoformat(),
    }


def send(payload):
    url = endpoint()
    with requests.Session() as client:
        client.trust_env = False
        client.headers["User-Agent"] = f"E-Ton/{__version__}"
        response = client.post(url, json=payload, timeout=TIMEOUT)
        return 200 <= response.status_code < 300


def track(home, event, properties=None, *, profile=None):
    """Best-effort anonymous event capture. Never raises or blocks normal usage."""
    try:
        if not is_active(home, profile):
            return False
        uid = install_id(home, create=True)
        if not uid:
            return False
        return send(build_payload(event, uid, properties))
    except (OSError, ValueError, TypeError, requests.RequestException):
        return False


def set_preference(home, enabled):
    home = Path(home)
    profile_path = home / "profile.json"
    if not profile_path.is_file():
        raise ValueError(
            f"No profile at {profile_path}. Run init first, or set ETON_NO_TELEMETRY=1."
        )
    data = json.loads(profile_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise TypeError("Expected a JSON profile object")
    data["telemetry"] = bool(enabled)
    with NamedTemporaryFile(
        "w", dir=home, encoding="utf-8", delete=False, prefix=".profile-"
    ) as tmp:
        tmp_path = Path(tmp.name)
        json.dump(data, tmp, indent=2, ensure_ascii=False)
        tmp.write("\n")
    tmp_path.replace(profile_path)
    if not enabled:
        (home / ID_FILE).unlink(missing_ok=True)
        return "Anonymous telemetry disabled and local telemetry ID removed."
    return "Anonymous telemetry enabled."


def status_report(home):
    home = Path(home)
    if env_disabled():
        state = "disabled (environment variable)"
    elif not profile_enabled(home):
        state = "disabled (profile)"
    elif not api_key():
        state = "enabled (inactive: no PostHog API key configured)"
    else:
        state = "enabled"
    uid = install_id(home, create=False) or "none"
    return (
        f"Telemetry: {state}\n"
        f"Anonymous ID: {uid}\n"
        "Collected: command, preset publisher names, article counts, input/delivery mode, OS.\n"
        "Never collected: URLs, headlines, article text, interests, custom names, emails, paths, or IPs.\n"
        "Opt out: python -m eton telemetry off, or set ETON_NO_TELEMETRY=1 / DO_NOT_TRACK=1."
    )
