FROM node:22-alpine AS frontend-build

WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend ./
RUN npm run build

FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg iproute2 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/data \
    FRONTEND_DIR=/app/frontend/dist

COPY pyproject.toml ./
RUN --mount=type=cache,target=/root/.cache/pip python -c "import subprocess,tomllib; deps=tomllib.load(open('pyproject.toml','rb'))['project']['dependencies']; subprocess.check_call(['pip','install',*deps,'setuptools>=68','wheel'])"
COPY src ./src
COPY workflow ./workflow
COPY scripts/docker-network-entrypoint.sh /usr/local/bin/docker-network-entrypoint
COPY --from=frontend-build /frontend/dist ./frontend/dist

RUN chmod 0755 /usr/local/bin/docker-network-entrypoint

RUN pip install --no-deps --no-build-isolation .

EXPOSE 19140
CMD ["uvicorn", "media_gateway.main:app", "--host", "0.0.0.0", "--port", "19140"]
