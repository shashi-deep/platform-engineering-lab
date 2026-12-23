# 04: Container image diet

A comparison of three images for the same Python service, by size, contents and behaviour under a read-only
filesystem with no capabilities. The shortest Dockerfile works, but it also ships a compiler, a package
manager and a shell, and runs as root.

## Run it

```
uv run pytest -q .                 # the service itself, no Docker needed
uv run python check.py             # needs Docker and syft
```

To try the lean image:

```
docker build -t diet .
docker run --rm -p 8080:8080 --read-only --cap-drop ALL --security-opt no-new-privileges diet
curl --data "one two three" localhost:8080/words
```

## Output

From `check.py` in CI, on linux/amd64:

```
image                size  packages  package types
naive           1122.7 MB       483  471 deb, 7 binary, 5 python
naive-on-slim    127.3 MB        96  87 deb, 7 binary, 2 python
lean              60.2 MB        39  38 deb, 1 python

image          mode     result
naive          default  works=True, uid=0, capabilities=14, shell=True, writable=['/app', '/tmp']
naive          locked   works=False, error=OSError: [Errno 30] Read-only file system: '/app/access.log'
naive-on-slim  default  works=True, uid=0, capabilities=14, shell=True, writable=['/app', '/tmp']
naive-on-slim  locked   works=False, error=OSError: [Errno 30] Read-only file system: '/app/access.log'
lean           default  works=True, uid=65532, capabilities=0, shell=False, writable=['/tmp']
lean           locked   works=True, uid=65532, capabilities=0, shell=False, writable=[]

all checks passed
```

- `naive` is [Dockerfile.naive](Dockerfile.naive) on the full Python image.
- `naive-on-slim` is the same file on the slim Python image.
- `lean` is [Dockerfile](Dockerfile): two stages, and
  [distroless](https://github.com/GoogleContainerTools/distroless) Python at the end.
- `locked` means `--read-only --cap-drop ALL --security-opt no-new-privileges`.

Most of the size saving comes from the base image. Changing it from the full one to `slim` removes 995.4 of
the 1062.5 MB that the lean image saves. The other changes mainly remove the shell, the package manager and
root.

The naive image fails when locked down because it writes a log file next to its code. The lean one
logs to standard output, so it needs no writable folder.

## How it works

1. The first stage installs the one dependency from a file with hashes, using pip on
   `python:3.13-slim-trixie`. The last stage copies only the installed files. Both have Python 3.13 on
   Debian 13, which matters as soon as a dependency has compiled parts.
2. The service has an endpoint that reports what an attacker could do in this process: its user, its
   capabilities, whether there is a shell, and which folders it can write to. `check.py` reads it in
   both modes and fails if the lean image is not as strict as expected.
3. The files belong to root and the user is set last, so the service cannot change its own code. With the
   `nonroot` tag of the base image, Docker makes `/app` belong to that user, and the check fails.
4. Base images are pinned by digest. A test fails if one is not.

## Limits

- Size is the sum of the unpacked layers as syft reports it. The download is smaller.
- Fewer packages means less to patch. The remaining ones can still have known vulnerabilities, and this
  project does not scan for them.
- Without a shell, `docker exec` cannot be used for debugging. A debug container next to it can.
- A pinned digest gets no security fixes until it is updated, so updates need automation.
- `Dockerfile.naive` was written as a bad example. It does not represent a published image.
- The `/runtime` endpoint exists for this measurement and does not belong in a real service.

[dive](https://github.com/wagoodman/dive) shows what each layer of an image adds.
