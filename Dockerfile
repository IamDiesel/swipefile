# Das Abbild des Dienstes: Python, Texterkennung und alle Pakete. Der Quelltext kommt als Ordner dazu
# (docker-compose.yml), damit ein Update nur "git pull" und einen Neustart braucht. Der Dienst startet so auch ohne
# Internet und in Sekunden; frueher wurden Pakete und Texterkennung bei jedem Start nachgeladen.
# Neu gebaut wird nur, wenn sich pyproject.toml aendert:  docker compose up -d --build brainmanager
# (scripts/aktualisieren.ps1 macht das von selbst).
FROM python:3.13-slim
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends tesseract-ocr tesseract-ocr-deu \
    && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml /tmp/pyproject.toml
# die Pakete des Dienstes und pytest, damit scripts/pruefen.py im Container alles pruefen kann
RUN python -c "import tomllib; p = tomllib.load(open('/tmp/pyproject.toml', 'rb'))['project']; print('\n'.join(p['dependencies'] + p['optional-dependencies']['dev']))" > /tmp/pakete.txt \
    && pip install --no-cache-dir --root-user-action=ignore -r /tmp/pakete.txt
WORKDIR /app
ENV PYTHONPATH=/app PYTHONDONTWRITEBYTECODE=1
CMD ["uvicorn", "brainmanager.api:app", "--host", "0.0.0.0", "--port", "8000"]
