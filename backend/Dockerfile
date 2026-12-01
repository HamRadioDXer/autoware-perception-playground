FROM python:3.10-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update && apt-get install -y --no-install-recommends \
      fonts-noto-cjk \
      libharfbuzz-subset0 \
      libjpeg62-turbo \
      libpango-1.0-0 \
      libpangoft2-1.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app/backend
COPY pyproject.toml ./
COPY app ./app
COPY alembic.ini ./alembic.ini
COPY alembic ./alembic
COPY docker-entrypoint.sh /usr/local/bin/teaching-backend-entrypoint
RUN pip install '.[pdf]'

RUN chmod 0555 /usr/local/bin/teaching-backend-entrypoint \
    && groupadd --system --gid 10001 teaching \
    && useradd --system --uid 10001 --gid 10001 --create-home teaching \
    && mkdir -p /app/data /app/configs /tmp/teaching_bag_manager \
    && chown -R teaching:teaching /app /tmp/teaching_bag_manager
USER teaching

EXPOSE 8000
ENTRYPOINT ["teaching-backend-entrypoint"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
