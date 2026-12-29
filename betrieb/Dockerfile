# Lotwise: ein Container, ein Prozess. Bauen aus der Wurzel des Repos:
#   docker build -f betrieb/Dockerfile -t lotwise:local .
# oder mit Compose: siehe compose.build.yml
# Für amd64 und arm64 (alle Pakete kommen als fertige Wheels, es wird nichts übersetzt):
#   docker buildx build --platform linux/amd64,linux/arm64 -f betrieb/Dockerfile -t lotwise:local .
# Pakete: betrieb/requirements.txt, erzeugt aus uv.lock mit Hashes (`uv export --frozen --no-dev --no-emit-project --no-header
#   --format requirements-txt -o betrieb/requirements.txt`); pip nimmt nichts ohne passenden Hash.
# Basis: python:3.13-slim, festgelegt per Digest der Mehrarchitektur-Liste. Zum Aktualisieren neuen Digest eintragen, neu bauen, testen.
FROM python:3.13-slim@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1 \
    LOTWISE_PFAD=/daten LOTWISE_HOST=0.0.0.0 LOTWISE_PORT=8000
# Nach einem großen Import geht der Speicher wirklich zurück ans System (lotwise/plaetze.py, malloc_trim); mit Pythons eigener Verwaltung
# blieben davon rund 80 MiB liegen, und mem_limit in compose.yml rechnet damit nicht
ENV PYTHONMALLOC=malloc MALLOC_ARENA_MAX=2

# tzdata für LOTWISE_ZEITZONE; Nutzer ohne Anmeldung und ohne Shell; /daten gehört ihm (ein neues benanntes Volume erbt das)
RUN apt-get update \
 && apt-get install -y --no-install-recommends tzdata \
 && rm -rf /var/lib/apt/lists/* \
 && groupadd --gid 10001 lotwise \
 && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin lotwise \
 && mkdir /daten \
 && chown 10001:10001 /daten \
 && chmod 700 /daten

# pip wird danach entfernt: Lotwise braucht es im Betrieb nicht, und es bringt eigene Kopien fremder Pakete mit.
COPY betrieb/requirements.txt /tmp/requirements.txt
RUN pip install --require-hashes --only-binary :all: --no-deps -r /tmp/requirements.txt \
 && rm /tmp/requirements.txt \
 && pip uninstall --yes --root-user-action=ignore pip

WORKDIR /app
COPY lotwise /app/lotwise
COPY oberflaeche /app/oberflaeche
COPY LICENSE NOTICE.md /app/

LABEL org.opencontainers.image.title="lotwise" \
      org.opencontainers.image.description="Lotwise: return per purchase, reads bank statements" \
      org.opencontainers.image.licenses="AGPL-3.0-only"
USER 10001:10001
VOLUME ["/daten"]
EXPOSE 8000
# /healthz antwortet ohne Anmeldung; eine Ausnahme (auch 503) lässt den Befehl scheitern
HEALTHCHECK --interval=60s --timeout=5s --start-period=30s --retries=3 \
  CMD ["python", "-c", "import os,urllib.request as u; u.urlopen('http://127.0.0.1:'+os.environ['LOTWISE_PORT']+'/healthz', timeout=4)"]
CMD ["python", "-m", "lotwise"]
