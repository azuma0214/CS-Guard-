FROM python:3.12-slim
WORKDIR /srv
ENV PYTHONPATH=/srv/backend:/srv PYTHONDONTWRITEBYTECODE=1 LLM_USAGE_FILE=/srv/state/.llm_usage.json
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && mkdir /srv/state && chown 10001:10001 /srv/state
COPY docs/CS-Guard-spec.md docs/CS-Guard-spec.md
COPY backend/ backend/
COPY shopbot/ shopbot/
COPY eval/ eval/
COPY data/orders/ data/orders/
COPY data/faq/faq.json data/faq/thresholds.json data/faq/vectors.json data/faq/
COPY data/judge/few_shot.json data/judge/
COPY data/policies/ data/policies/
COPY data/scenarios/ data/scenarios/
USER 10001:10001
