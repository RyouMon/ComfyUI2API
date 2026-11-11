FROM node:22-alpine AS frontend-build

WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend ./
RUN npm run build

FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATA_DIR=/data \
    WORKFLOW_TEMPLATE_PATH=/app/workflow/API模板.json \
    FRONTEND_DIR=/app/frontend/dist

COPY pyproject.toml ./
COPY src ./src
COPY workflow ./workflow
COPY --from=frontend-build /frontend/dist ./frontend/dist

RUN pip install --no-cache-dir .

EXPOSE 19140
CMD ["uvicorn", "media_gateway.main:app", "--host", "0.0.0.0", "--port", "19140"]
