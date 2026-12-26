"""Import untrusted reader choices. Network endpoints come from the local app."""

import json
import re
import sys
from pathlib import Path

from . import delivery, schedule
from .__main__ import load_profile

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
OPTIONS = json.loads((EXAMPLES / "onboarding.json").read_text(encoding="utf-8"))
LIMIT = 16 * 1024
SETTINGS_PAGE = "https://e-ton.netlify.app/settings"


def _require(condition):
    if not condition:
        raise ValueError("Invalid E-Ton setup file")


def _keys(obj, *names):
    _require(isinstance(obj, dict) and obj.keys() == set(names))


def _choices(values, allowed, *, optional=False):
    _require(isinstance(values, list) and (optional or values))
    _require(all(isinstance(v, str) and v in allowed for v in values))
    _require(len(set(values)) == len(values))
    return values


def _email(value):
    _require(isinstance(value, str) and len(value) <= 254)
    _require(
        re.fullmatch(r"[A-Za-z0-9_+%-]+(?:\.[A-Za-z0-9_+%-]+)*@[A-Za-z0-9.-]+", value)
    )
    return value


def read_setup(path):
    with Path(path).open("rb") as stream:
        raw = stream.read(LIMIT + 1)
    _require(len(raw) <= LIMIT)
    return parse_setup(json.loads(raw.decode("utf-8")))


def parse_setup(data):
    _keys(
        data,
        "version",
        "publishers",
        "interests",
        "max_articles",
        "schedule",
        "delivery",
    )
    _require(type(data["version"]) is int and data["version"] == 1)
    profile = load_profile(EXAMPLES / "israel.json")
    by_name = {p["name"]: p for p in profile["publishers"]}
    names = _choices(data["publishers"], by_name)
    profile["publishers"] = [by_name[n] for n in names]
    profile["interests"] = _choices(data["interests"], OPTIONS["topics"], optional=True)
    cap = data["max_articles"]
    _require(type(cap) is int and 1 <= cap <= 100)
    profile["max_articles"] = cap
    profile["telemetry"] = False

    plan = data["schedule"]
    if plan is not None:
        _keys(plan, "days", "time")
        _choices(plan["days"], schedule.DAY_NAMES)
        _require(
            isinstance(plan["time"], str)
            and re.fullmatch("[0-9]{2}:[0-9]{2}", plan["time"])
        )
        schedule.parse_time(plan["time"])

    handoff = data["delivery"]
    _require(isinstance(handoff, dict))
    if handoff.get("mode") == "email":
        _keys(handoff, "mode", "sender", "kindle")
        preset = delivery.preset_for(_email(handoff["sender"]))
        _require(preset)
        _email(handoff["kindle"])
        handoff.update({key: preset[key] for key in ("smtp_host", "port", "security")})
        delivery.validate_email_settings(handoff)
    else:
        _keys(handoff, "mode")
        _require(handoff["mode"] in ("local", "manual"))
    profile["delivery"] = handoff
    return profile, plan


def can_schedule():
    """A schedule keeps pointing at this program, so the Mac app must be in its final place."""
    if sys.platform != "darwin":
        return False
    if not getattr(sys, "frozen", False):
        return True
    app = Path(sys.executable).resolve().parents[2]
    return app.parent in (Path("/Applications"), Path.home() / "Applications")


def ensure_new(home):
    if (home / "profile.json").exists() or schedule.plist_path(home).exists():
        raise FileExistsError("Reader profile or schedule already exists")


def install(home, profile, plan, *, password=None):
    """Called only after local confirmation of the profile and any recurring sends."""
    ensure_new(home)
    settings = profile["delivery"]
    email = settings["mode"] == "email"
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    existing = delivery.read_keychain_password(settings) if email else None
    if email:
        if existing and password:
            raise FileExistsError("Keychain entry already exists")
        if not (existing or password):
            raise ValueError("App password required")
        delivery.test_connection(settings, password=existing or password)

    path = home / "profile.json"
    stored = False
    with path.open("x", encoding="utf-8") as file:
        try:
            path.chmod(0o600)
            json.dump(profile, file, ensure_ascii=False, indent=2)
            file.flush()
            if email and not existing:
                delivery.store_password(settings, password, replace=False)
                stored = True
            if plan:
                schedule.install(
                    home,
                    profile,
                    time_str=plan["time"],
                    days=",".join(plan["days"]),
                    deliver=email,
                )
        except BaseException:  # Ctrl+C in the terminal must undo this too.
            path.unlink(missing_ok=True)
            if plan and schedule.plist_path(home).exists():
                schedule.remove(home)
            if stored:
                delivery.delete_password(settings)
            raise
