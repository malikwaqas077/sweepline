FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY sweepline ./sweepline
COPY frontend ./frontend
ENV PATH="/app/.venv/bin:$PATH"
RUN useradd -r app && mkdir data && chown app data
USER app
VOLUME /app/data
EXPOSE 8000
CMD ["uvicorn", "sweepline.api:app", "--host", "0.0.0.0", "--port", "8000"]
