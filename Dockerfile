FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

RUN useradd --create-home --uid 1000 bot
COPY pyproject.toml ./
COPY salon_bot ./salon_bot
RUN pip install --no-cache-dir . && mkdir -p /app/data && chown bot:bot /app/data
COPY salon.toml ./

USER bot
CMD ["python", "-m", "salon_bot"]
