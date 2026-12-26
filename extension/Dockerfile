# Costruisce l'estensione senza Node sul PC: le cartelle per Chrome finiscono in /out, che è extension/.
FROM node:22-bookworm-slim
WORKDIR /build
COPY widget/package.json widget/package-lock.json widget/
COPY extension/package.json extension/package-lock.json extension/
RUN npm ci --prefix widget --no-audit --no-fund && npm ci --prefix extension --no-audit --no-fund
COPY widget/ widget/
COPY extension/ extension/
RUN cd extension && npm run build && npm run build:unical
# i file prendono il proprietario della cartella: su Linux resterebbero di root
CMD ["sh", "-c", "cp -r extension/dist extension/dist-unical /out/ && chown -R $(stat -c %u:%g /out) /out/dist /out/dist-unical && echo 'Pronte: extension/dist-unical (ticket.unical.it) ed extension/dist (copia di prova)'"]
