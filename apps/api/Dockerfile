FROM python:3.14-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir .
COPY alembic.ini ./
COPY alembic ./alembic
RUN useradd --create-home finsight
USER finsight
EXPOSE 8000
# migrate (owner role) + seed, then serve. Password must already be set (`finsight set-password`).
CMD ["sh", "-c", "alembic upgrade head && finsight seed && uvicorn finsight.main:app --host 0.0.0.0 --port 8000 --proxy-headers"]
