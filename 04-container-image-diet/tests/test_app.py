import io
import json
import re
from pathlib import Path

import app

HERE = Path(__file__).parents[1]


def request(method: str, path: str, body: bytes = b"") -> tuple[str, dict]:
    seen = []
    environ = {"REQUEST_METHOD": method, "PATH_INFO": path, "wsgi.input": io.BytesIO(body)}
    content = app.app(environ, lambda status, headers: seen.append(status))
    return seen[0], json.loads(b"".join(content))


def test_service():
    assert request("GET", "/healthz") == ("200 OK", {"status": "ok"})
    assert request("POST", "/words", "two  wörds\n".encode()) == ("200 OK", {"words": 2})
    assert request("GET", "/nothing")[0] == "404 Not Found"


def test_every_base_image_is_pinned_by_digest():
    for name in ("Dockerfile", "Dockerfile.naive"):
        text = (HERE / name).read_text("utf-8")
        images = re.findall(r"^(?:FROM|ARG BASE=)\s*([a-z][^\s]*)", text, re.MULTILINE)
        assert images and all(re.search(r"@sha256:[0-9a-f]{64}$", image) for image in images)


def test_the_final_stage_is_not_root():
    last_stage = (HERE / "Dockerfile").read_text("utf-8").rpartition("\nFROM ")[2]
    assert re.search(r"^USER 65532:65532$", last_stage, re.MULTILINE)
