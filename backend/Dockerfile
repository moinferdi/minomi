# syntax=docker/dockerfile:1

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Install dependencies and application code
COPY pyproject.toml ./
COPY app ./app
RUN pip install --no-cache-dir .

# Alembic migrations and start script
COPY alembic.ini entrypoint.sh ./
COPY alembic ./alembic
RUN chmod +x entrypoint.sh

# Do not run as root. The media directory (mount point of the Docker volume)
# gets the permissions of appuser; Docker copies them from the image when the
# named volume is first created.
RUN useradd --create-home appuser \
    && mkdir -p /app/media \
    && chown appuser:appuser /app/media
USER appuser

EXPOSE 8000

ENTRYPOINT ["./entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
