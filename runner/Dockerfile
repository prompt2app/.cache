# Self-hosted runner for the "generate" job (AI writes code + verify gates), see runner/README.md.
# Everything the job would otherwise install on every run is baked in here.
FROM ubuntu:24.04
ARG RUNNER_VERSION
ENV DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl wget git jq procps zip unzip file openssl sudo gnupg ripgrep \
      build-essential pkg-config libwebkit2gtk-4.1-dev libxdo-dev libssl-dev \
      libayatana-appindicator3-dev librsvg2-dev libasound2-dev \
      python3 python3-pip python3-pil python3-openpyxl pandoc poppler-utils \
 && curl -fsSL https://deb.nodesource.com/setup_22.x | bash - && apt-get install -y nodejs \
 && curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg -o /usr/share/keyrings/gh.gpg \
 && echo "deb [signed-by=/usr/share/keyrings/gh.gpg] https://cli.github.com/packages stable main" > /etc/apt/sources.list.d/gh.list \
 && apt-get update && apt-get install -y gh \
 && rm -rf /var/lib/apt/lists/*
RUN npm install -g pnpm@10 @anthropic-ai/claude-code && npm cache clean --force
# Non-root user; no sudo rights (the "sudo" package is only there so scripts that call it fail clearly).
RUN useradd -m -u 1001 -s /bin/bash runner
USER runner
WORKDIR /home/runner
ENV CARGO_HOME=/home/runner/.cargo RUSTUP_HOME=/home/runner/.rustup PATH=/home/runner/.cargo/bin:$PATH
RUN curl -fsSL https://sh.rustup.rs | sh -s -- -y --profile minimal --component clippy \
 && mkdir -p actions-runner && cd actions-runner \
 && curl -fsSL "https://github.com/actions/runner/releases/download/v${RUNNER_VERSION}/actions-runner-linux-x64-${RUNNER_VERSION}.tar.gz" | tar xz
USER root
RUN /home/runner/actions-runner/bin/installdependencies.sh && rm -rf /var/lib/apt/lists/*
USER runner
# Caches live on the host (mounted at /cache) so builds stay warm between jobs.
ENV CARGO_TARGET_DIR=/cache/target npm_config_cache=/cache/npm npm_config_store_dir=/cache/pnpm \
    P2A_PREINSTALLED=1
COPY --chown=runner entrypoint.sh /home/runner/entrypoint.sh
ENTRYPOINT ["/home/runner/entrypoint.sh"]
