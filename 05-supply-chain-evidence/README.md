# 05: Supply chain evidence

Signed evidence for a build archive, so that a deployment can check that the file is the one CI built and
what is inside. A list of the contents (an SBOM) is signed together with the hash of the archive, and a
separate CI job checks both. The checks are tested with six tampered cases.

## Run it

The build and the tests run anywhere. Signing needs
[cosign](https://github.com/sigstore/cosign) 3.1 and [syft](https://github.com/anchore/syft).

```
uv run pytest -q .
uv run python evidence.py build app.tar.gz
uv run python drills.py        # needs cosign and syft
```

## Output

From `drills.py` in CI. The keys exist only for the run:

```
nothing changed
    ACCEPTED  signature good, 4 packages match
one bit of the archive flipped
    REJECTED  signature: provided artifact digests do not match digests in statement
a source file edited and the archive rebuilt
    REJECTED  signature: provided artifact digests do not match digests in statement
the edited archive signed with an unknown key
    REJECTED  signature: could not verify envelope: accepted signatures do not match threshold, Found: 0, Expected 1
the evidence of another archive
    REJECTED  signature: provided artifact digests do not match digests in statement
the SBOM edited after signing
    REJECTED  signature: could not verify envelope: accepted signatures do not match threshold, Found: 0, Expected 1
a well signed SBOM that leaves out a package
    REJECTED  contents: not in the SBOM: rich==15.0.0
7 of 7 drills ended as they should
```

The last case is the reason for the second check. The signature is good, because the right key signed
an incomplete list. cosign accepts it. Comparing the SBOM with the archive finds the missing package.

## How it works

1. Build: dependencies are installed from a file with hashes. The archive has a fixed order,
   owner, mode and time, so building twice in one job gives the same SHA-256. CI compares the bytes.
2. Describe: syft lists the packages inside the archive as SPDX JSON.
3. Sign: `cosign attest-blob` signs a statement that holds the hash of the archive and the SBOM.
4. Verify: another job downloads the archive and the signed statement, and gets the public key by
   a separate route, as a job output. It checks the signature, then compares the SBOM with the
   package metadata inside the archive, and only then runs the program.

## Throwaway key and GitHub attestation

`drills.py` and the verify job use a key that exists for one run. That works in a private repository too, and
nothing is uploaded. The two alternatives have conditions:

- On a free plan, [GitHub attestations](https://github.com/actions/attest/blob/v4.2.2/README.md) work
  only in public repositories.
- Keyless signing with cosign writes the repository and workflow name to a public log that cannot be
  edited. `evidence.py` signs with an empty signing configuration, so nothing is uploaded.

A key that is thrown away proves that the archive did not change between the two jobs. It does not
prove to anyone outside this workflow who built it. For that, `ci.yml` has a job named
`supply-chain-attest`, which uses `actions/attest` and `gh attestation verify`. It runs on each push while
the repository is public. In its
[first run](https://github.com/shashi-deep/platform-engineering-lab/actions/runs/51265332176) the
attestation was created and verified. This route does write to the public log.

## Limits

- The key and the build share one job. Malicious code in the build could sign whatever it likes.
- The SBOM check covers Python packages that carry metadata. It does not see copied source files.
- The same bytes are promised for one machine and one set of tools, not across platforms.
- A correct SBOM says what is inside, not whether it is safe.

## Sources

- [cosign attest-blob](https://github.com/sigstore/cosign/blob/v3.1.7/doc/cosign_attest-blob.md) and
  [verify-blob-attestation](https://github.com/sigstore/cosign/blob/v3.1.7/doc/cosign_verify-blob-attestation.md)
- [SLSA](https://slsa.dev/) describes the levels that a build system can reach
