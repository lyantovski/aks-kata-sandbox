# Kata Sandbox Studio - code-interpreter session (Solution 1). Runs inside every Kata v2 micro-VM
# (SandboxTemplate code-interpreter). HTTP API on :8080 - see session_agent.py.
#
# Build:  docker build -t sandbox-studio/session apps/sandbox-studio/session
# Try it: docker run --rm -p 8080:8080 -e INIT_SECONDS=3 sandbox-studio/session
#         curl localhost:8080/state
# In the cluster: STUDIO_SESSION_IMAGE=<acr>/sandbox-studio/session:<tag> ./scripts/sandbox-studio/deploy.sh
# Without a registry, deploy.sh inlines session_agent.py into the template (python3 -c) on the same base image.
ARG BASE_IMAGE=mcr.microsoft.com/azurelinux/base/python:3.12.16-2-azl3.0.20261128-amd64@sha256:be45ee4623e8b4fda12aeca78f1013e6421fede433c94201ceb399735a34c23f
FROM ${BASE_IMAGE}

LABEL org.opencontainers.image.title="sandbox-studio-session" \
      org.opencontainers.image.description="Code-interpreter session agent for Kata v2 sandboxes (snapshot/restore demo)" \
      org.opencontainers.image.source="https://github.com/lyantovski/aks-kata-sandbox"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    INIT_SECONDS=30

WORKDIR /app
COPY session_agent.py /app/

# Untrusted code runs in this process: no root inside the guest either.
# Journal paths: /var/tmp (world-writable) and /scratch (emptyDir medium: Memory in the pod).
USER 65532:65532
EXPOSE 8080
ENTRYPOINT ["python3", "-u", "/app/session_agent.py"]
