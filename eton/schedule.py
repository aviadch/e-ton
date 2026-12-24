"""macOS launchd scheduling for unattended E-Ton builds and Kindle delivery."""

import hashlib
import json
import os
import plistlib
import re
import socket
import subprocess
import sys
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import delivery

ROOT = Path(__file__).resolve().parents[1]
DAY_NAMES = ("sun", "mon", "tue", "wed", "thu", "fri", "sat")
DAY_ALIASES = {
    "sun": 0,
    "sunday": 0,
    "mon": 1,
    "monday": 1,
    "tue": 2,
    "tues": 2,
    "tuesday": 2,
    "wed": 3,
    "wednesday": 3,
    "thu": 4,
    "thur": 4,
    "thurs": 4,
    "thursday": 4,
    "fri": 5,
    "friday": 5,
    "sat": 6,
    "saturday": 6,
}


def agents_dir():
    return Path.home() / "Library/LaunchAgents"


def label_for(home):
    resolved = Path(home).expanduser().resolve()
    default_home = (Path.home() / ".e-ton").resolve()
    if resolved == default_home:
        return "org.eton.schedule"
    digest = hashlib.sha256(str(resolved).encode("utf-8")).hexdigest()[:12]
    return f"org.eton.schedule.{digest}"


def plist_path(home):
    return agents_dir() / f"{label_for(home)}.plist"


def parse_time(value):
    if not isinstance(value, str):
        raise ValueError("Time must be HH:MM in 24-hour format")
    match = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", value)
    if not match:
        raise ValueError("Time must be HH:MM in 24-hour format (e.g. 07:00)")
    hour, minute = int(match.group(1)), int(match.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError("Time must be between 00:00 and 23:59")
    return hour, minute


def parse_days(value):
    if value is None:
        return None
    raw = value.strip().lower()
    if raw in ("", "daily", "every", "all"):
        return None
    if raw == "weekdays":
        return [1, 2, 3, 4, 5]
    if raw in ("israel-weekdays", "il-weekdays"):
        return [0, 1, 2, 3, 4]
    days = set()
    for part in raw.split(","):
        token = part.strip()
        if not token:
            raise ValueError(f"Invalid day specification: {value}")
        if "-" in token:
            pieces = token.split("-")
            if len(pieces) != 2 or pieces[0] not in DAY_ALIASES or pieces[1] not in DAY_ALIASES:
                raise ValueError(f"Invalid day range: {token}")
            start, end = DAY_ALIASES[pieces[0]], DAY_ALIASES[pieces[1]]
            cur = start
            while True:
                days.add(cur)
                if cur == end:
                    break
                cur = (cur + 1) % 7
        else:
            if token not in DAY_ALIASES:
                raise ValueError(f"Unknown day name: {token}")
            days.add(DAY_ALIASES[token])
    if len(days) == 7:
        return None
    return sorted(days)


def format_schedule(hour, minute, weekdays):
    clock = f"{hour:02d}:{minute:02d}"
    if weekdays is None:
        return f"daily {clock}"
    if weekdays == [0, 1, 2, 3, 4]:
        return f"sun-thu {clock}"
    if weekdays == [0, 1, 2, 3, 4, 5]:
        return f"sun-fri {clock}"
    if weekdays == [1, 2, 3, 4, 5]:
        return f"mon-fri {clock}"
    return f"{','.join(DAY_NAMES[d] for d in weekdays)} {clock}"


def calendar_intervals(hour, minute, weekdays):
    if weekdays is None:
        return {"Hour": hour, "Minute": minute}
    return [{"Weekday": day, "Hour": hour, "Minute": minute} for day in weekdays]


def build_plist(
    home,
    *,
    hour,
    minute,
    weekdays,
    front_pages=None,
    deliver=False,
    wait_network=30,
    python_executable=None,
):
    resolved_home = Path(home).expanduser().resolve()
    exe = str(python_executable or sys.executable)
    frozen = getattr(sys, "frozen", False) and python_executable is None
    program = [
        exe,
        *([] if frozen else ["-m", "eton"]),
        "--home",
        str(resolved_home),
        "schedule",
        "run",
        "--wait-network",
        str(int(wait_network)),
    ]
    if front_pages:
        program.extend(["--front-pages", *front_pages])
    if deliver:
        program.append("--deliver")
    log_path = str(resolved_home / "schedule.log")
    return {
        "Label": label_for(resolved_home),
        "ProgramArguments": program,
        "WorkingDirectory": str(resolved_home if frozen else ROOT),
        "StartCalendarInterval": calendar_intervals(hour, minute, weekdays),
        "StandardOutPath": log_path,
        "StandardErrorPath": log_path,
        "Umask": 0o077,
        "EnvironmentVariables": {
            "PYTHONUNBUFFERED": "1",
            "LANG": "en_US.UTF-8",
        },
    }


def _domain():
    return f"gui/{os.getuid()}"


def _bootout(label):
    subprocess.run(
        ["/bin/launchctl", "bootout", f"{_domain()}/{label}"],
        capture_output=True,
        text=True,
        check=False,
    )


def _bootstrap(path):
    result = subprocess.run(
        ["/bin/launchctl", "bootstrap", _domain(), str(path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip() or f"exit {result.returncode}"
        raise ValueError(f"launchctl bootstrap failed: {detail}")


def _is_loaded(label):
    result = subprocess.run(
        ["/bin/launchctl", "print", f"{_domain()}/{label}"],
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode == 0


def _update_profile_schedule(home, value):
    profile_path = Path(home) / "profile.json"
    if not profile_path.is_file():
        return
    data = json.loads(profile_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return
    data["schedule"] = value
    with NamedTemporaryFile(
        "w", dir=profile_path.parent, encoding="utf-8", delete=False, prefix=".profile-"
    ) as tmp:
        tmp_path = Path(tmp.name)
        json.dump(data, tmp, indent=2, ensure_ascii=False)
        tmp.write("\n")
    os.chmod(tmp_path, 0o600)
    tmp_path.replace(profile_path)


def _require_macos():
    if sys.platform != "darwin":
        raise ValueError(
            "Built-in launchd scheduling is currently supported on macOS. "
            "See README.md for cron examples."
        )


def install(
    home,
    profile,
    *,
    time_str="07:00",
    days="daily",
    front_pages=None,
    deliver=False,
    wait_network=30,
):
    _require_macos()
    if wait_network < 0 or wait_network > 300:
        raise ValueError("wait_network must be between 0 and 300 seconds")
    hour, minute = parse_time(time_str)
    weekdays = parse_days(days)
    known = {p["name"] for p in profile.get("publishers", [])}
    if front_pages:
        unknown = [name for name in front_pages if name not in known]
        if unknown:
            raise ValueError(
                f"Unknown publisher {', '.join(unknown)}. "
                f"Choose from {', '.join(sorted(known))}"
            )
        selected_pages = list(dict.fromkeys(front_pages))
    elif profile.get("publishers") and not profile.get("sources"):
        selected_pages = [p["name"] for p in profile["publishers"]]
    else:
        selected_pages = []
    if deliver:
        settings = profile.get("delivery", {})
        if settings.get("mode") != "email":
            raise ValueError(
                "Configure email delivery before enabling scheduled delivery. "
                "Run: python -m eton deliver --setup (or --guide for step-by-step instructions)"
            )
        delivery.validate_email_settings(settings)
        if not delivery.has_password(settings):
            raise ValueError(
                "Store the SMTP password in macOS Keychain first: "
                "python -m eton deliver --set-password"
            )
    resolved_home = Path(home).expanduser().resolve()
    resolved_home.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = plist_path(resolved_home)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = build_plist(
        resolved_home,
        hour=hour,
        minute=minute,
        weekdays=weekdays,
        front_pages=selected_pages,
        deliver=deliver,
        wait_network=wait_network,
    )
    with NamedTemporaryFile(
        "wb", dir=target.parent, delete=False, prefix=".eton-plist-"
    ) as tmp:
        tmp_path = Path(tmp.name)
        plistlib.dump(payload, tmp)
    os.chmod(tmp_path, 0o600)
    tmp_path.replace(target)
    label = payload["Label"]
    _bootout(label)
    _bootstrap(target)
    schedule_label = format_schedule(hour, minute, weekdays)
    _update_profile_schedule(resolved_home, schedule_label)
    sources_desc = (
        ", ".join(selected_pages) if selected_pages else "configured profile sources"
    )
    delivery_desc = "email (auto-deliver)" if deliver else "local archive only"
    return (
        f"Installed macOS LaunchAgent ({label}).\n"
        f"Schedule: {schedule_label} (local Mac time)\n"
        f"Sources: {sources_desc}\n"
        f"Delivery: {delivery_desc}\n"
        f"Plist: {target}\n"
        f"Log: {resolved_home / 'schedule.log'}"
    )


def remove(home):
    _require_macos()
    resolved_home = Path(home).expanduser().resolve()
    label = label_for(resolved_home)
    target = plist_path(resolved_home)
    _bootout(label)
    existed = target.exists()
    target.unlink(missing_ok=True)
    _update_profile_schedule(resolved_home, "on demand")
    if existed:
        return f"Removed macOS LaunchAgent ({label})."
    return f"No scheduled LaunchAgent found ({label})."


def _describe_interval(interval):
    if isinstance(interval, dict):
        return format_schedule(interval["Hour"], interval["Minute"], None)
    if isinstance(interval, list) and interval:
        hour = interval[0]["Hour"]
        minute = interval[0]["Minute"]
        weekdays = sorted(entry["Weekday"] for entry in interval if "Weekday" in entry)
        return format_schedule(hour, minute, weekdays or None)
    return "unknown"


def _extract_front_pages(program_args):
    if "--front-pages" not in program_args:
        return []
    idx = program_args.index("--front-pages") + 1
    names = []
    while idx < len(program_args) and not program_args[idx].startswith("--"):
        names.append(program_args[idx])
        idx += 1
    return names


def status(home):
    _require_macos()
    resolved_home = Path(home).expanduser().resolve()
    label = label_for(resolved_home)
    target = plist_path(resolved_home)
    if not target.is_file():
        return f"Schedule: not installed ({label})"
    data = plistlib.loads(target.read_bytes())
    loaded = _is_loaded(label)
    interval = _describe_interval(data.get("StartCalendarInterval"))
    args = data.get("ProgramArguments", [])
    pages = _extract_front_pages(args)
    auto_deliver = "--deliver" in args
    log_path = Path(data.get("StandardOutPath", resolved_home / "schedule.log"))
    lines = [
        f"Schedule: {interval} (local Mac time)",
        f"LaunchAgent: {label} ({'loaded' if loaded else 'not loaded'})",
        f"Sources: {', '.join(pages) if pages else 'configured profile sources'}",
        f"Auto-deliver: {'yes' if auto_deliver else 'no'}",
        f"Plist: {target}",
        f"Log: {log_path}",
    ]
    if log_path.is_file():
        tail = [
            line.strip()
            for line in log_path.read_text(encoding="utf-8", errors="replace").splitlines()
            if line.strip()
        ]
        if tail:
            lines.append(f"Last log: {tail[-1]}")
    return "\n".join(lines)


def wait_for_network(hosts, timeout=30):
    candidates = [h for h in dict.fromkeys(hosts) if h]
    if timeout <= 0 or not candidates:
        return True
    deadline = time.monotonic() + timeout
    while True:
        for host in candidates:
            try:
                socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
                return True
            except OSError:
                continue
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(2.0, remaining))
