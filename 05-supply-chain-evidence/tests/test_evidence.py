import base64
import json
import os
import tarfile

import evidence
import pytest


def spdx(*packages: str) -> dict:
    def entry(text):
        name, version = text.split("==")
        locator = f"pkg:pypi/{name}@{version}"
        return {
            "name": name,
            "versionInfo": version,
            "externalRefs": [{"referenceType": "purl", "referenceLocator": locator}],
        }

    system = {"name": "app.tar.gz", "versionInfo": "1"}
    return {"spdxVersion": "SPDX-2.3", "packages": [system, *map(entry, packages)]}


@pytest.fixture
def archive(tmp_path):
    folder = tmp_path / "content"
    for name, version in (("rich", "15.0.0"), ("Markdown_It.py", "4.0.0")):
        info = folder / "packages" / f"{name}-{version}.dist-info"
        info.mkdir(parents=True)
        (info / "METADATA").write_text(f"Name: {name}\nVersion: {version}\n\nText", "utf-8")
    evidence.pack(folder, tmp_path / "app.tar.gz")
    return tmp_path / "app.tar.gz"


def test_the_same_files_give_the_same_bytes(tmp_path):
    for name, order, time in (("a", "xY", 1_000_000_000), ("b", "Yx", 1_700_000_000)):
        (tmp_path / name).mkdir()
        for file in order:
            (tmp_path / name / file).write_text(file, "utf-8")
            os.utime(tmp_path / name / file, (time, time))
        evidence.pack(tmp_path / name, tmp_path / f"{name}.tar.gz")
    first = (tmp_path / "a.tar.gz").read_bytes()
    assert first == (tmp_path / "b.tar.gz").read_bytes()
    assert first[4:8] == bytes(4)  # the time field of the gzip header
    with tarfile.open(tmp_path / "a.tar.gz") as archive:
        assert archive.getnames() == ["Y", "x"]


def test_a_complete_sbom_matches(archive):
    assert evidence.check_contents(archive, spdx("rich==15.0.0", "markdown-it-py==4.0.0")) == 2


@pytest.mark.parametrize(
    ("sbom", "message"),
    [
        (spdx("rich==15.0.0"), "not in the SBOM: markdown-it-py==4.0.0"),
        (spdx("rich==14.0.0", "markdown-it-py==4.0.0"), "not in the SBOM: rich==15.0.0"),
        (spdx("rich==15.0.0", "markdown-it-py==4.0.0", "six==1.17.0"), "only in the SBOM: six"),
        ({}, "not in the SBOM"),
    ],
)
def test_an_sbom_that_does_not_match_is_rejected(archive, sbom, message):
    with pytest.raises(evidence.Rejected, match=message):
        evidence.check_contents(archive, sbom)


def test_contents_are_never_read_when_the_signature_is_bad(archive, tmp_path, monkeypatch):
    def refuse(*_):
        raise evidence.Rejected("signature: no")

    monkeypatch.setattr(evidence, "check_signature", refuse)
    with pytest.raises(evidence.Rejected, match="signature"):
        evidence.verify(archive, tmp_path / "no-such-bundle", tmp_path / "key")


def test_the_sbom_is_read_from_the_signed_payload(tmp_path):
    payload = base64.b64encode(json.dumps({"predicate": spdx("rich==15.0.0")}).encode()).decode()
    (tmp_path / "bundle").write_text(json.dumps({"dsseEnvelope": {"payload": payload}}), "utf-8")
    assert evidence.packages_listed(evidence.signed_sbom(tmp_path / "bundle")) == {"rich==15.0.0"}
