"""Build a release archive, sign a list of its contents (SBOM), and check both later.

    python evidence.py build  app.tar.gz
    python evidence.py sign   app.tar.gz --bundle app.bundle.json --key release.key
    python evidence.py verify app.tar.gz --bundle app.bundle.json --key release.pub

`verify` asks two questions. Did the owner of the key sign this exact file? Does the signed SBOM
list the packages that are really inside? Signing needs cosign and syft, verifying needs cosign.
"""

from __future__ import annotations

import argparse
import base64
import email
import gzip
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

HERE = Path(__file__).parent


class Rejected(Exception):
    pass


def pack(folder: Path, target: Path) -> None:
    """Same files in, same bytes out: fixed order, owner, mode and time."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.PAX_FORMAT) as archive:
        for path in sorted(folder.rglob("*"), key=Path.as_posix):
            if path.is_dir():
                continue
            info = tarfile.TarInfo(path.relative_to(folder).as_posix())
            info.size, info.mode = path.stat().st_size, 0o644
            with path.open("rb") as content:
                archive.addfile(info, content)
    target.write_bytes(gzip.compress(buffer.getvalue(), mtime=0))


def build(target: Path) -> None:
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        shutil.copytree(HERE / "app", folder, dirs_exist_ok=True)
        install = ["uv", "pip", "install", "--quiet", "--require-hashes", "--no-compile-bytecode"]
        install += ["--target", str(folder / "packages")]
        subprocess.run([*install, "--requirement", str(HERE / "requirements.txt")], check=True)
        shutil.rmtree(folder / "packages" / "bin", ignore_errors=True)  # holds absolute paths
        (folder / "packages" / ".lock").unlink(missing_ok=True)
        pack(folder, target)


def run(*command: str) -> str:
    env = os.environ | {"COSIGN_PASSWORD": ""}  # keys here live for one job, with no password
    result = subprocess.run(command, capture_output=True, text=True, env=env, check=False)
    if result.returncode:
        raise SystemExit(f"{' '.join(command)}\n{result.stderr}")
    return result.stdout


def describe(archive: Path) -> dict:
    return json.loads(run("syft", "scan", f"file:{archive}", "--output", "spdx-json", "--quiet"))


def sign(archive: Path, sbom: dict, bundle: Path, key: Path) -> None:
    with tempfile.TemporaryDirectory() as folder:
        predicate, config = Path(folder, "sbom.json"), Path(folder, "signing.json")
        predicate.write_text(json.dumps(sbom), "utf-8")
        # An empty signing config: no upload to the public Sigstore log, which would keep a
        # permanent record of a repository that may be private.
        run("cosign", "signing-config", "create", "--out", str(config))
        command = ["cosign", "attest-blob", "--key", str(key), "--signing-config", str(config)]
        command += ["--type", "spdxjson", "--predicate", str(predicate), "--yes"]
        run(*command, "--bundle", str(bundle), str(archive))


def normal(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def packages_inside(archive: Path) -> set[str]:
    found = set()
    with tarfile.open(archive) as tar:
        for member in tar:
            if member.name.endswith(".dist-info/METADATA"):
                metadata = email.message_from_binary_file(tar.extractfile(member))
                found.add(f"{normal(metadata['Name'])}=={metadata['Version']}")
    return found


def packages_listed(sbom: dict) -> set[str]:
    """Python packages in an SPDX 2.x JSON document."""
    return {
        f"{normal(package['name'])}=={package['versionInfo']}"
        for package in sbom.get("packages", [])
        for ref in package.get("externalRefs", [])
        if ref["referenceLocator"].startswith("pkg:pypi/")
    }


def signed_sbom(bundle: Path) -> dict:
    """The SBOM inside a Sigstore bundle. Only trust it after cosign has checked the bundle."""
    envelope = json.loads(bundle.read_text("utf-8"))["dsseEnvelope"]
    return json.loads(base64.b64decode(envelope["payload"]))["predicate"]


def check_signature(archive: Path, bundle: Path, key: Path) -> None:
    command = ["cosign", "verify-blob-attestation", "--key", str(key), "--bundle", str(bundle)]
    command += ["--type", "spdxjson", "--rekor-threshold=0", "--timestamp-threshold=0"]
    result = subprocess.run([*command, str(archive)], capture_output=True, text=True, check=False)
    if result.returncode:
        reason = result.stderr.strip().rpartition("failed to verify signature: ")[2]
        raise Rejected(f"signature: {reason}")


def check_contents(archive: Path, sbom: dict) -> int:
    inside, listed = packages_inside(archive), packages_listed(sbom)
    if inside - listed:
        raise Rejected(f"contents: not in the SBOM: {', '.join(sorted(inside - listed))}")
    if listed - inside:
        raise Rejected(f"contents: only in the SBOM: {', '.join(sorted(listed - inside))}")
    return len(inside)


def verify(archive: Path, bundle: Path, key: Path) -> int:
    check_signature(archive, bundle, key)
    return check_contents(archive, signed_sbom(bundle))


def main() -> int:
    parser = argparse.ArgumentParser(description="Build an archive or check its evidence")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("build").add_argument("archive", type=Path)
    for name in ("sign", "verify"):
        command = commands.add_parser(name)
        command.add_argument("archive", type=Path)
        command.add_argument("--bundle", type=Path, required=True)
        command.add_argument("--key", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "build":
        build(args.archive)
        return 0
    if args.command == "sign":
        sign(args.archive, describe(args.archive), args.bundle, args.key)
        return 0
    try:
        count = verify(args.archive, args.bundle, args.key)
    except Rejected as reason:
        print(f"REJECTED  {reason}")
        return 1
    print(f"ACCEPTED  signature is good and all {count} packages are in the signed SBOM")
    return 0


if __name__ == "__main__":
    sys.exit(main())
