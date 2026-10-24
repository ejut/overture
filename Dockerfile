FROM python:3.14-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY pyproject.toml README.md ./
COPY src/ src/
RUN pip install .
# fpcalc (Chromaprint) fingerprints songs for the AcoustID lookup.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libchromaprint-tools \
    && rm -rf /var/lib/apt/lists/*
# The UI is plain static files (no build step).
COPY web/ web/

# Run unprivileged. To write to a mounted music library, run the container as the owner of
# the files (compose: `user: "1000:1000"`); /data must be writable by that user.
RUN useradd --uid 1000 --create-home overture && mkdir /data && chown overture /data
USER overture
ENV OVERTURE_DATA_DIR=/data
VOLUME /data
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health')"

CMD ["uvicorn", "overture.main:app", "--host", "0.0.0.0", "--port", "8000"]
