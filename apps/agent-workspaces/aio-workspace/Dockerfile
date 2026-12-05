# Agent Workspaces - AIO Sandbox workspace image (Solution 2), one per agent task in a Kata v2 micro-VM.
# Thin layer over the pinned upstream image (https://github.com/agent-infra/sandbox, Apache-2.0):
# browser + shell + files + VS Code + VNC + MCP on :8080, protected by SANDBOX_API_KEY.
#
# The default deployment runs the upstream image directly (WS_IMAGE in scripts/config.sh). Build this one
# when workspaces need organisation-specific tooling, then deploy with WS_IMAGE=<acr>/agent-workspaces/aio-workspace:<tag>.
#   docker build -t agent-workspaces/aio-workspace apps/agent-workspaces/aio-workspace   (~3.4 GB base)
#   ./scripts/agent-workspaces/build-images.sh --with-aio
ARG AIO_BASE_IMAGE=ghcr.io/agent-infra/sandbox:1.11.0@sha256:6328d7fd2f0ff0b4c147c3d05b3df1ce331f4a482eb6e550ecd64ed1fcf906e7
FROM ${AIO_BASE_IMAGE}

LABEL org.opencontainers.image.title="agent-workspaces-aio-workspace" \
      org.opencontainers.image.description="AIO Sandbox workspace for browser/coding agents on AKS Kata v2" \
      org.opencontainers.image.source="https://github.com/lyantovski/aks-kata-sandbox" \
      org.opencontainers.image.base.name="ghcr.io/agent-infra/sandbox:1.11.0"

# Agent-friendly git defaults for every repo cloned in the workspace: never commit test artifacts or
# dependencies by accident (the orchestrator collects `git add -A`), and never block on a pager or prompt.
COPY gitignore-agent /etc/gitignore-agent
RUN git config --system core.excludesFile /etc/gitignore-agent \
 && git config --system core.pager cat \
 && git config --system init.defaultBranch main \
 && git config --system advice.detachedHead false

# Add organisation-specific tooling here (internal CA, CLIs, language runtimes, pre-warmed caches).

# Keep the upstream user and entrypoint (supervisord starts browser, VNC, code-server and the API).
EXPOSE 8080
ENTRYPOINT ["/opt/gem/run.sh"]
