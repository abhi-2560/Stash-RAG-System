FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.12.5 /uv /bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/srv/.venv/bin:$PATH" \
    PYTHONPATH=/srv \
    PYTHONUNBUFFERED=1

WORKDIR /srv

COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev

# PDF layout and table models, so the worker never downloads anything while running.
# The ONNX copy of the layout model is not used.
ENV DOCLING_ARTIFACTS_PATH=/opt/docling-models
RUN docling-tools models download --quiet --output-dir "$DOCLING_ARTIFACTS_PATH" layout tableformer \
    && rm -rf "$DOCLING_ARTIFACTS_PATH"/*-onnx /root/.cache

COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app

# A new volume mounted at /data copies this folder's owner.
RUN useradd --create-home --uid 1000 app && install -d -o app -g app /data
USER app

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
