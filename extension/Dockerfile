# Costruisce l'estensione senza Node sul PC: la cartella per Chrome finisce in /out, che è extension/.
FROM node:22-bookworm-slim
WORKDIR /build
COPY widget/package.json widget/package-lock.json widget/
COPY extension/package.json extension/package-lock.json extension/
RUN npm ci --prefix widget --no-audit --no-fund && npm ci --prefix extension --no-audit --no-fund
COPY widget/ widget/
COPY extension/ extension/
RUN cd extension && npm run build && npm run build:prova
# Quale cartella copiare: dist per ticket.unical.it, dist-prova per la copia di prova (docker-compose.extension.yml).
# I file prendono il proprietario di /out: su Linux resterebbero di root.
ENTRYPOINT ["sh", "-c", "cp -r extension/$0 /out/ && chown -R $(stat -c %u:%g /out) /out/$0 && echo Pronta: extension/$0"]
CMD ["dist"]
