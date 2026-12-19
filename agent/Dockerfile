FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY agent/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY agent/app ./app
COPY agent/tests ./tests

# le conversazioni salvate (AGENT_DB_PATH): il volume montato qui prende il proprietario della cartella
RUN mkdir -p /data && chown 10001:10001 /data

USER 10001:10001
EXPOSE 8001
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001"]
