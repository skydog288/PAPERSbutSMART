# PAPERSbutSMART – Docker-Image
# Bauen:   docker build -t papersbutsmart .
# Starten: siehe docker-compose.yml und README („Installation“)
FROM python:3.13-slim

ARG APP_VERSION=dev
LABEL org.opencontainers.image.title="PAPERSbutSMART" \
      org.opencontainers.image.description="Selbst gehostete, private Haushaltsverwaltung: Verträge, Fristen, Konten, Versicherungen, Dokumente" \
      org.opencontainers.image.version="${APP_VERSION}"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DATA_DIR=/data \
    TZ=Europe/Berlin

WORKDIR /app

# Erst nur die Abhängigkeiten – so geht der Neubau nach Code-Änderungen schneller
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
 && useradd -r -u 1000 -m app \
 && mkdir -p /data /backup && chown app:app /data /backup

COPY app/ /app/
# Leserechte unabhängig davon setzen, wie die Dateien auf den Host kopiert wurden
RUN chmod -R a+rX /app

# Läuft ohne Administratorrechte im Container
USER app
VOLUME ["/data"]
# /backup: Ziel für das tägliche Backup – wird in docker-compose.yml eingebunden
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health')" || exit 1

# Ein Worker (SQLite), mehrere Threads
CMD ["gunicorn", "--bind", "0.0.0.0:8080", "--workers", "1", "--threads", "8", "--access-logfile", "-", "app:app"]
