"""A small web service: POST text to /words and get a word count back."""

import json
import os
import sys
from pathlib import Path

from waitress import serve


def writable(folder: str) -> bool:
    probe = Path(folder, ".probe")
    try:
        probe.touch()
        probe.unlink()
    except OSError:
        return False
    return True


def runtime() -> dict:
    """What an attacker would get after taking over this process."""
    status = Path("/proc/self/status").read_text()
    capabilities = next(line.split()[1] for line in status.splitlines() if "CapEff" in line)
    return {
        "uid": os.getuid(),
        "capabilities": int(capabilities, 16).bit_count(),
        "shell": Path("/bin/sh").exists(),
        "writable": [folder for folder in ("/app", "/tmp") if writable(folder)],
    }


def app(environ, start_response):
    route = environ["REQUEST_METHOD"], environ["PATH_INFO"]
    status, body = "200 OK", {}
    if route == ("GET", "/healthz"):
        body = {"status": "ok"}
    elif route == ("POST", "/words"):
        text = environ["wsgi.input"].read().decode("utf-8", "replace")
        body = {"words": len(text.split())}
    elif route == ("GET", "/runtime"):
        body = runtime()
    else:
        status, body = "404 Not Found", {"error": "no such page"}
    print(*route, status, file=LOG, flush=True)
    start_response(status, [("Content-Type", "application/json")])
    return [json.dumps(body).encode()]


LOG = open(os.environ["LOG_FILE"], "a") if "LOG_FILE" in os.environ else sys.stdout

if __name__ == "__main__":
    serve(app, host="0.0.0.0", port=8080, threads=4)
