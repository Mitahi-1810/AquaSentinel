FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 VAR_DIR=/app/var DATA_PACK=/app/Data_Pack
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 curl && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY Data_Pack ./Data_Pack
# Train the loss model at build time if it is missing (deterministic seed), so the image is self-contained
RUN test -f app/models/loss_model.txt || python -m app.train
RUN useradd -m aqua && mkdir -p /app/var && chown -R aqua /app/var
USER aqua
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s CMD curl -fs http://localhost:8000/health || exit 1
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
