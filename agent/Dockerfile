FROM python:3.12-slim AS agent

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

# Per l'estensione del browser l'agente legge anche i documenti e il codice fiscale, che nello stack legge Django: stesso
# codice, stesse versioni.
FROM agent AS extension
USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-ita poppler-utils \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir pypdf==7.4.1 pillow==13.0.0
COPY uniticket/extensions/assistant/document.py uniticket/extensions/assistant/fiscal_code.py ./app/
USER 10001:10001
