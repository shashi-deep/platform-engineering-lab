# 04: Container image diet

The shortest Dockerfile for a Python service works, and ships a compiler, a package manager and a
shell next to that service, all running as root. This project builds the same service three ways, measures the
images, and runs each one with a read-only filesystem and no capabilities.

## Run it

```
uv run pytest -q .                 # the service itself, no Docker needed
uv run python check.py             # needs Docker and syft
```

To try the small image by hand:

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

**Most of the saving comes from the base image.** Changing the base image from the full one to `slim` removes
995.4 of the 1062.5 MB that the lean image saves. The rest of the work is less about size: it takes away
the shell, the package manager and root.

The naive image fails when locked down because it writes a log file next to its code. The lean one
logs to standard output, so it needs no writable folder.

## How it works

1. The first stage installs the one dependency from a file with hashes, using pip on
   `python:3.13-slim-trixie`. The last stage copies only the installed files. Both have Python 3.13 on
   Debian 13, which matters as soon as a dependency has compiled parts.
2. The service has an endpoint that says what it could do if somebody took it over: its user, its
   capabilities, whether there is a shell, and which folders it can write to. `check.py` reads it in
   both modes and fails if the lean image is not as strict as expected.
3. That check found a mistake in the first version. It used the `nonroot` tag, and Docker then made
   `/app` belong to that user, so the service could have changed its own code. Now the files belong
   to root and the user is set last.
4. Base images are pinned by digest. A test fails if one is not.

## Limits

- Size is the sum of the unpacked layers as syft reports it. The download is smaller.
- Fewer packages means less to patch. It does not mean that the rest has no known holes, and this
  project does not scan for them.
- No shell also means no `docker exec` for debugging. Use a debug container next to it.
- A pinned digest gets no security fixes until somebody updates it. Automate that.
- The naive file is a bad example that I wrote, not a measurement of anybody's image.

[dive](https://github.com/wagoodman/dive) shows what each layer of an image adds.
