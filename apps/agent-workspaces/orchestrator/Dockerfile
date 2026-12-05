# Agent Workspaces - orchestrator + portal (Solution 2). Trusted control plane: runs the LLM agent loop
# (Azure OpenAI via Workload Identity), drives AIO Sandbox workspaces over their HTTP API, opens GitHub PRs
# (token from Key Vault) and reverse-proxies VNC / VS Code. Python stdlib only.
#
# Build:  docker build -t agent-workspaces/orchestrator apps/agent-workspaces/orchestrator
#         ./scripts/agent-workspaces/build-images.sh   (ACR, then WS_ORCHESTRATOR_IMAGE=... deploy.sh)
# Deploy without a registry: deploy.sh mounts server.py + index.html from a ConfigMap on the same base image.
ARG BASE_IMAGE=mcr.microsoft.com/azurelinux/base/python:3.12.16-2-azl3.0.20261128-amd64@sha256:be45ee4623e8b4fda12aeca78f1013e6421fede433c94201ceb399735a34c23f
FROM ${BASE_IMAGE}

LABEL org.opencontainers.image.title="agent-workspaces-orchestrator" \
      org.opencontainers.image.description="Agent Workspaces orchestrator: browser/coding agents in AIO Sandbox micro-VMs on AKS" \
      org.opencontainers.image.source="https://github.com/lyantovski/aks-kata-sandbox"

# The base image only has ca-certificates-base (Microsoft roots). Outbound TLS to GitHub needs the
# full public root store. (The Deployment additionally mounts a pinned Mozilla bundle via SSL_CERT_FILE.)
RUN tdnf install -y ca-certificates && tdnf clean all

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY server.py index.html /app/

# Matches the Deployment securityContext (runAsNonRoot, uid/gid 65532, read-only root filesystem).
USER 65532:65532
EXPOSE 8000
ENTRYPOINT ["python3", "-u", "/app/server.py"]
