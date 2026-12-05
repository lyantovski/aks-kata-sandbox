# Kata Sandbox Studio - portal (Solution 1): web UI + API that manages Sandboxes, warm-pool claims,
# snapshots and restores through the Kubernetes API (in-cluster ServiceAccount). Python stdlib only.
#
# Build:  docker build -t sandbox-studio/portal apps/sandbox-studio/portal
#         ./scripts/sandbox-studio/build-images.sh        (ACR, then STUDIO_PORTAL_IMAGE=... deploy.sh)
# Deploy without a registry: deploy.sh mounts server.py + index.html from a ConfigMap on the same base image.
ARG BASE_IMAGE=mcr.microsoft.com/azurelinux/base/python:3.12.16-2-azl3.0.20261128-amd64@sha256:be45ee4623e8b4fda12aeca78f1013e6421fede433c94201ceb399735a34c23f
FROM ${BASE_IMAGE}

LABEL org.opencontainers.image.title="sandbox-studio-portal" \
      org.opencontainers.image.description="Kata Sandbox Studio portal: Agent Sandbox warm pool, Pod snapshot and restore on AKS" \
      org.opencontainers.image.source="https://github.com/lyantovski/aks-kata-sandbox"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY server.py index.html /app/

# Matches the Deployment securityContext (runAsNonRoot, uid/gid 65532, read-only root filesystem).
USER 65532:65532
EXPOSE 8000
ENTRYPOINT ["python3", "-u", "/app/server.py"]
