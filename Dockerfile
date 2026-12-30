FROM python:3.12-slim
WORKDIR /app
COPY ai_beta/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY ai_beta /app/ai_beta
COPY index.html classic.html paint-flow.html status.html job.html proposal.html admin.html terms.html privacy.html lab.html match.css estimate.js palette.js account.js pro.js /app/
COPY vendor /app/vendor
RUN useradd -m beta
USER beta
CMD ["sh", "-c", "gunicorn --workers 1 --threads 4 --timeout 210 --bind 0.0.0.0:${PORT:-8080} ai_beta.app:app"]
