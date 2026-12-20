ARG NODE_IMAGE=node:20-bookworm-slim
ARG PYTHON_IMAGE=python:3.12-slim-bookworm

FROM ${NODE_IMAGE} AS ui
WORKDIR /app/frontend
COPY frontend/package*.json frontend/.npmrc ./
RUN npm ci
COPY frontend/vite.config.ts frontend/tsconfig.json frontend/index.html ./
COPY frontend/src/ ./src/
RUN npm run build

FROM ${PYTHON_IMAGE}
WORKDIR /app
COPY docker/pip.conf /etc/pip.conf
COPY backend/requirements.lock ./backend/
RUN --mount=type=cache,target=/root/.cache/pip \
    python -m pip install --timeout 90 --retries 4 -r backend/requirements.lock
COPY backend/app/ ./backend/app/
COPY --from=ui /app/backend/app/static ./backend/app/static
ENV APP_DATA_DIR=/app/data PYTHONPATH=/app/backend PYTHONDONTWRITEBYTECODE=1
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
