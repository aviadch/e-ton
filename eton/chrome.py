"""One local CLI request per Chrome approval. No HTTP listener or browser profile access."""

import base64
import hashlib
import json
import shlex
import socket
import struct
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from .sources import public_url

ROOT = Path(__file__).resolve().parents[1]
HOST = "org.eton.reader"
LIMIT = 16 * 1024 * 1024
HEADER = struct.Struct("=I")  # Chrome Native Messaging uses native byte order.


def manifest():
    return json.loads((ROOT / "chrome/manifest.json").read_text(encoding="utf-8"))


def origin():
    digest = hashlib.sha256(base64.b64decode(manifest()["key"])).hexdigest()
    return (
        "chrome-extension://" + "".join(chr(97 + int(n, 16)) for n in digest[:32]) + "/"
    )


def directory():
    if sys.platform == "darwin":
        return (
            Path.home()
            / "Library/Application Support/Google/Chrome/NativeMessagingHosts"
        )
    if sys.platform.startswith("linux"):
        return Path.home() / ".config/google-chrome/NativeMessagingHosts"
    raise ValueError("The Chrome integration currently supports macOS and Linux")


def register(remove=False):
    dest = directory()
    path = dest / (HOST + ".json")
    script = dest / HOST
    marker = "# E-Ton Chrome native messaging host"
    if script.exists() and marker not in script.read_text():
        raise ValueError("An unrelated native launcher already exists")
    if path.exists() and json.loads(path.read_text()).get("path") != str(script):
        raise ValueError("A different Chrome host is registered under this name")
    if remove:
        path.unlink(missing_ok=True)
        script.unlink(missing_ok=True)
        print("E-Ton native host removed. Remove the extension separately in Chrome.")
        return
    dest.mkdir(parents=True, exist_ok=True)
    # Keep shell quoting correct even when the checkout or virtualenv contains spaces.
    script.write_text(
        f"#!/bin/sh\n{marker}\ncd {shlex.quote(str(ROOT))} || exit 1\n"
        f'exec {shlex.quote(sys.executable)} -m eton.chrome "$@"\n'
    )
    script.chmod(0o700)
    path.write_text(
        json.dumps(
            {
                "name": HOST,
                "description": "E-Ton local reader",
                "path": str(script),
                "type": "stdio",
                "allowed_origins": [origin()],
            },
            indent=2,
        )
        + "\n"
    )
    print(f"Load unpacked extension in Chrome: {ROOT / 'chrome'}")


def write_frame(stream, data):
    raw = json.dumps(data, ensure_ascii=False).encode()
    if len(raw) > LIMIT:
        raise ValueError("Chrome message exceeds the batch size limit")
    stream.write(HEADER.pack(len(raw)) + raw)
    stream.flush()


def read_frame(stream):
    header = stream.read(HEADER.size)
    if len(header) != HEADER.size:
        raise ValueError("Chrome disconnected before completing the request")
    (length,) = HEADER.unpack(header)
    if not 0 < length <= LIMIT:
        raise ValueError("Invalid Chrome message size")
    raw = stream.read(length)
    if len(raw) != length:
        raise ValueError("Incomplete Chrome message")
    return json.loads(raw)


def endpoint():
    return Path.home() / ".e-ton" / "chrome.sock"


def bridge():
    """Chrome starts this process. Forward only framed messages to the waiting CLI."""
    if sys.argv[1:2] != [origin()]:
        raise ValueError("Unexpected extension origin")
    import select

    with socket.socket(socket.AF_UNIX) as client:
        client.connect(str(endpoint()))
        with client.makefile("rwb") as pipe:
            write_frame(sys.stdout.buffer, read_frame(pipe))
            ready, _, _ = select.select([sys.stdin.buffer, client], [], [], 1200)
            if sys.stdin.buffer not in ready:
                return
            write_frame(pipe, read_frame(sys.stdin.buffer))
            write_frame(sys.stdout.buffer, read_frame(pipe))


def request(items):
    """Bind each browser result to an approved article URL and its configured selectors."""
    allowed = set(manifest()["optional_host_permissions"])
    pages = []
    for item in items:
        parts = public_url(item.url)
        if f"https://{parts.hostname}/*" not in allowed:
            raise ValueError(f"Chrome publisher unavailable: {parts.hostname}")
        if len(item.url) > 4096 or "file" in item.source:
            raise ValueError("Chrome needs individual online article URLs")
        fields = (
            "selector",
            "body_selector",
            "headline_selector",
            "lead_selector",
            "author_selector",
        )
        pages.append(
            {
                "url": item.url,
                "name": item.source["name"],
                "selectors": {k: item.source[k] for k in fields if k in item.source},
            }
        )
    return {"pages": pages}


def collect(items):
    if not items:
        return {}
    batch = request(items)
    if not (directory() / (HOST + ".json")).exists():
        raise ValueError(
            "Run python -m eton chrome-install and load the chrome folder first"
        )
    path = endpoint()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # A private, unique socket plus an exclusive link keeps concurrent runs separate.
    with (
        TemporaryDirectory(dir=path.parent) as tmp,
        socket.socket(socket.AF_UNIX) as server,
    ):
        address = Path(tmp) / "in"
        server.bind(str(address))
        address.chmod(0o600)
        server.listen(1)
        try:
            path.symlink_to(address)
        except FileExistsError:
            raise ValueError(
                f"Another Chrome request exists. If it crashed, remove {path}"
            ) from None
        try:
            return exchange(server, items, batch)
        finally:
            path.unlink(missing_ok=True)


def exchange(server, items, batch):
    print(
        "Click E-Ton in Chrome to review this batch (waiting up to 3 minutes).",
        file=sys.stderr,
        flush=True,
    )
    server.settimeout(180)
    client, _ = server.accept()
    server.close()
    with client:
        client.settimeout(180 + 30 * len(items))
        with client.makefile("rwb") as pipe:
            write_frame(pipe, batch)
            response = read_frame(pipe)
            if not isinstance(response, dict):
                raise TypeError("Invalid Chrome response")
            if response.get("cancelled"):
                raise ValueError("Chrome import cancelled. No edition created.")
            rows = response.get("results")
            if not isinstance(rows, list) or len(rows) != len(items):
                raise ValueError("Incomplete Chrome batch")
            for item, row in zip(items, rows, strict=True):
                if not isinstance(row, dict) or row.get("url") != item.url:
                    raise ValueError("Chrome returned an unexpected URL")
            write_frame(pipe, {"received": True})
            return {item.id: row for item, row in zip(items, rows, strict=True)}


if __name__ == "__main__":
    try:
        bridge()
    except (OSError, ValueError):
        sys.exit(1)
