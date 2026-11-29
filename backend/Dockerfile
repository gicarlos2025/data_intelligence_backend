FROM python:3.12.14-slim-bookworm@sha256:392307d22300de8b5986851a12d9176dfc0fc073e65bf6523ebd7dcbeb23564e

ENV PATH="/opt/venv/bin:${PATH}" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
ENV UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON_DOWNLOADS=never
RUN --mount=type=bind,source=backend,target=/src/backend \
    --mount=type=bind,source=fixtures,target=/src/fixtures \
    --mount=type=secret,id=build_ca \
    if [ -s /run/secrets/build_ca ]; then \
        export PIP_CERT=/run/secrets/build_ca SSL_CERT_FILE=/run/secrets/build_ca; \
    fi \
    && install -d -m 0755 /srv/backend \
    && install -d -m 0700 -o 10001 -g 10001 /srv/.dev-storage \
    && cd /srv/backend \
    && cp /src/backend/pyproject.toml /src/backend/uv.lock ./ \
    && pip install --no-cache-dir uv==0.13.9 \
    && uv sync --locked --no-dev --no-cache \
    && pip uninstall --yes uv \
    && cp -r /src/backend/app /src/backend/migrations /src/backend/alembic.ini ./ \
    && cp -r /src/fixtures /srv/fixtures \
    && chmod -R a+rX /srv/backend /srv/fixtures
WORKDIR /srv/backend
USER 10001:10001
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
