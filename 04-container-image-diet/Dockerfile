# Stage 1 has pip and a shell. Nothing from it ships except the installed packages.
FROM python:3.13-slim-trixie@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534 AS build
COPY requirements.txt .
RUN pip install --no-cache-dir --require-hashes --target /packages -r requirements.txt

# Stage 2 has Python 3.13 from Debian 13, but no pip, no apt and no shell.
# The files stay owned by root, so the service cannot change its own code.
FROM gcr.io/distroless/python3-debian13:latest@sha256:d8a7b1a5a8bacc87574b8e37fafaa834f87acfca20ee2cbeddda6f4c8fa4764d
WORKDIR /app
COPY --from=build /packages /packages
COPY app.py .
ENV PYTHONPATH=/packages PYTHONDONTWRITEBYTECODE=1
USER 65532:65532
EXPOSE 8080
ENTRYPOINT ["/usr/bin/python3", "app.py"]
