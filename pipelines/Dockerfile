FROM python:3.14-slim
WORKDIR /workspace
COPY pyproject.toml uv.lock ./
COPY pipelines ./pipelines
COPY taxonomy ./taxonomy
RUN pip install --no-cache-dir uv && uv sync --no-dev --frozen
COPY datasets ./datasets
ENV PATH="/workspace/.venv/bin:$PATH" PYTHONPATH=/workspace/pipelines
EXPOSE 8000
CMD ["uvicorn", "scopeatlas.api:app", "--host", "0.0.0.0", "--port", "8000"]
