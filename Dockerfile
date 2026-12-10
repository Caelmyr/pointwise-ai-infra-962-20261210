FROM python:3.11-slim
WORKDIR /app
COPY src ./src
COPY examples ./examples
ENV PYTHONPATH=/app/src PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
EXPOSE 20490
CMD ["python3", "-m", "projection_port", "--db", "/data/projection.sqlite3", "serve", "--host", "0.0.0.0"]
