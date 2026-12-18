FROM node:22-bookworm-slim AS widget-build

WORKDIR /build/widget
COPY widget/package.json widget/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY widget/ ./
RUN npm run build:widget

FROM upstream

# OCR delle scansioni e delle foto che l'utente dà all'assistente (pdftoppm, per le pagine dei PDF, c'è già)
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-ita \
    && rm -rf /var/lib/apt/lists/*

RUN python3 -m ensurepip --upgrade \
    && python3 -m pip install --no-cache-dir \
       django-unical-bootstrap-italia==2.0.1 \
       httpx==0.28.1 \
       qdrant-client==1.14.3 \
       python-codicefiscale==0.12.1 \
       pypdf==7.4.1

WORKDIR /app/uniticket

COPY uniticket/extensions /extensions
COPY --from=widget-build /build/widget/dist-widget/ /extensions/assistant/static/chat/vendor/

CMD ["python3", "manage.py", "runserver", "0.0.0.0:8000", "--noreload"]
