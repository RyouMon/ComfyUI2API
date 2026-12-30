FROM node:22-alpine AS frontend-build

WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend ./
RUN npm run build

FROM python:3.12-slim

# Keep downloads across retries/rebuilds when the Debian CDN returns a transient error.
RUN rm -f /etc/apt/apt.conf.d/docker-clean
RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt/lists,sharing=locked \
    apt-get -o Acquire::Retries=5 update && \
    for attempt in 1 2 3; do \
        apt-get -o Acquire::Retries=5 install -y --no-install-recommends ffmpeg iproute2 && exit 0; \
    done; exit 1

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/data \
    FRONTEND_DIR=/app/frontend/dist

ARG VCS_REF=unknown
LABEL org.opencontainers.image.source="https://github.com/RyouMon/ComfyUI2API" \
      org.opencontainers.image.revision="$VCS_REF"

COPY pyproject.toml ./
RUN --mount=type=cache,target=/root/.cache/pip python -c "import subprocess,tomllib; deps=tomllib.load(open('pyproject.toml','rb'))['project']['dependencies']; subprocess.check_call(['pip','install',*deps,'setuptools>=68','wheel'])"
COPY src ./src
# Windows Git may check out the upstream repository with CRLF line endings.
# These files carry byte-level provenance hashes, so normalize them before the
# application verifies the recorded upstream SHA256 values.
RUN python -c 'from pathlib import Path; root=Path("/app/src/comfyui2api/assets/official/h3-prompt-writing"); paths=[root/"SKILL.md",root/"references/base-en.txt",root/"references/ref-en.txt"]; [p.write_bytes(p.read_bytes().replace(b"\r\n",b"\n")) for p in paths]'
RUN python -c 'from pathlib import Path; import hashlib,json; root=Path("/app/src/comfyui2api/assets/official/h3-prompt-writing"); manifest=json.loads((root/"manifest.json").read_text(encoding="utf-8-sig")); checks=[(root/item["path"],item) for item in manifest["files"]]; bad=[(str(p),len(p.read_bytes()),hashlib.sha256(p.read_bytes()).hexdigest(),item["bytes"],item["sha256"]) for p,item in checks if len(p.read_bytes()) != item["bytes"] or hashlib.sha256(p.read_bytes()).hexdigest() != item["sha256"]]; raise SystemExit("official asset hash mismatch: " + repr(bad) if bad else 0)'
COPY workflow ./workflow
COPY MANIFEST.in ./
COPY scripts/build_assets.py ./scripts/
COPY docs/api-design/*.html ./docs/api-design/
COPY docs/api-reference/volcengine-ark/vendor ./docs/api-reference/volcengine-ark/vendor
COPY scripts/docker-network-entrypoint.sh /usr/local/bin/docker-network-entrypoint
COPY --from=frontend-build /frontend/dist ./frontend/dist

RUN sed -i 's/\r$//' /usr/local/bin/docker-network-entrypoint && chmod 0755 /usr/local/bin/docker-network-entrypoint

RUN pip install --no-deps --no-build-isolation .

EXPOSE 18888
CMD ["uvicorn", "comfyui2api.main:app", "--host", "0.0.0.0", "--port", "18888"]
