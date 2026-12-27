FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH"

RUN apt-get update && apt-get install -y --no-install-recommends \
        git curl ca-certificates unzip \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.5.11 /uv /uvx /bin/

# TARGETARCH is amd64 or arm64; BuildKit sets it, the default covers other builders.
ARG TARGETARCH=amd64
ARG TRUFFLEHOG_VERSION=3.83.7
RUN set -eux; \
    base="https://github.com/trufflesecurity/trufflehog/releases/download/v${TRUFFLEHOG_VERSION}"; \
    archive="trufflehog_${TRUFFLEHOG_VERSION}_linux_${TARGETARCH}.tar.gz"; \
    curl -fsSL -o "/tmp/${archive}" "${base}/${archive}"; \
    curl -fsSL -o /tmp/checksums.txt "${base}/trufflehog_${TRUFFLEHOG_VERSION}_checksums.txt"; \
    (cd /tmp && grep " ${archive}\$" checksums.txt | sha256sum -c -); \
    tar -xzf "/tmp/${archive}" -C /usr/local/bin trufflehog; \
    rm -f "/tmp/${archive}" /tmp/checksums.txt; \
    chmod +x /usr/local/bin/trufflehog; \
    trufflehog --version

# nuclei and subfinder run the host discovery, exposure and JS domain scans.
# Each archive is checked against the checksums file published with the release.
ARG NUCLEI_VERSION=3.11.1
ARG SUBFINDER_VERSION=2.17.0
RUN set -eux; \
    for tool in "nuclei ${NUCLEI_VERSION}" "subfinder ${SUBFINDER_VERSION}"; do \
        set -- ${tool}; name="$1"; version="$2"; \
        base="https://github.com/projectdiscovery/${name}/releases/download/v${version}"; \
        archive="${name}_${version}_linux_${TARGETARCH}.zip"; \
        curl -fsSL -o "/tmp/${archive}" "${base}/${archive}"; \
        curl -fsSL -o /tmp/checksums.txt "${base}/${name}_${version}_checksums.txt"; \
        (cd /tmp && grep " ${archive}\$" checksums.txt | sha256sum -c -); \
        unzip -o "/tmp/${archive}" "${name}" -d /usr/local/bin; \
        rm -f "/tmp/${archive}" /tmp/checksums.txt; \
    done; \
    nuclei -version; \
    subfinder -version

# nuclei runs with -duc, so it never fetches templates itself. Bake them in.
RUN nuclei -update-templates

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project --no-dev

COPY . .
RUN uv sync --frozen --no-dev

EXPOSE 8000

CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "3", "api.wsgi:application"]
