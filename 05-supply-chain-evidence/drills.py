"""Sign a real archive, tamper with it in six ways, and see which check notices.

    python drills.py            needs cosign and syft on the PATH

The keys are made for one run and thrown away. Nothing is uploaded.
"""

import base64
import gzip
import json
import sys
import tempfile
from pathlib import Path

import evidence


def edit_signed_sbom(bundle: Path, target: Path) -> None:
    data = json.loads(bundle.read_text("utf-8"))
    statement = json.loads(base64.b64decode(data["dsseEnvelope"]["payload"]))
    statement["predicate"]["packages"].pop(0)
    data["dsseEnvelope"]["payload"] = base64.b64encode(json.dumps(statement).encode()).decode()
    target.write_text(json.dumps(data), "utf-8")


def main(folder: Path) -> int:
    ours, unknown = folder / "ours", folder / "unknown"
    for key in (ours, unknown):
        evidence.run("cosign", "generate-key-pair", "--output-key-prefix", str(key))

    good, one_bit, backdoor = (folder / f"{name}.tar.gz" for name in ("good", "bit", "backdoor"))
    evidence.build(good)
    content = bytearray(good.read_bytes())
    content[len(content) // 2] ^= 1
    one_bit.write_bytes(content)
    source = gzip.decompress(good.read_bytes())
    edited = source.replace(b'"worker", "ok"', b'"worker", "OK"')
    if edited == source:
        raise SystemExit("the line to edit is not in app/status.py")
    backdoor.write_bytes(gzip.compress(edited))

    sbom = evidence.describe(good)
    no_rich = sbom | {"packages": [item for item in sbom["packages"] if item["name"] != "rich"]}
    signed = {}
    for name, archive, contents, key in (
        ("good", good, sbom, ours),
        ("unknown", backdoor, sbom, unknown),
        ("incomplete", good, no_rich, ours),
        ("other", backdoor, sbom, ours),
    ):
        signed[name] = folder / f"{name}.json"
        evidence.sign(archive, contents, signed[name], key.with_suffix(".key"))
    signed["edited"] = folder / "edited.json"
    edit_signed_sbom(signed["good"], signed["edited"])

    drills = [
        ("nothing changed", good, "good"),
        ("one bit of the archive flipped", one_bit, "good"),
        ("a source file edited and the archive rebuilt", backdoor, "good"),
        ("the edited archive signed with an unknown key", backdoor, "unknown"),
        ("the evidence of another archive", good, "other"),
        ("the SBOM edited after signing", good, "edited"),
        ("a well signed SBOM that leaves out a package", good, "incomplete"),
    ]
    unexpected = 0
    for number, (title, archive, evidence_name) in enumerate(drills):
        try:
            count = evidence.verify(archive, signed[evidence_name], ours.with_suffix(".pub"))
            verdict = f"ACCEPTED  signature good, {count} packages match"
        except evidence.Rejected as reason:
            verdict = f"REJECTED  {reason}"
        print(f"{title}\n    {verdict}")
        unexpected += verdict.startswith("ACCEPTED") != (number == 0)
    print(f"{len(drills) - unexpected} of {len(drills)} drills ended as they should")
    return 1 if unexpected else 0


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as name:
        sys.exit(main(Path(name)))
