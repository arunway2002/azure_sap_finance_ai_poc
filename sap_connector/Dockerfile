# Two images from one file. Build from the repository root:
#   docker build -f sap_connector/Dockerfile --target connector -t sap-connector:0.1.0 .
#   docker build -f sap_connector/Dockerfile --target simulator -t sap-simulator:0.1.0 .
FROM python:3.13-slim AS base
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN useradd --create-home app
WORKDIR /app

FROM base AS simulator
COPY sap_connector/requirements-simulator.txt .
RUN pip install --no-cache-dir -r requirements-simulator.txt
COPY sap_connector/simulator.py .
COPY test_data/sap/sap_odata.json ./sap_odata.json
ENV SAP_TEST_DATA=/app/sap_odata.json
USER app
EXPOSE 8020
# Container Apps ends TLS in front of the container. These options keep https in the next-page links.
CMD ["uvicorn", "simulator:app", "--host", "0.0.0.0", "--port", "8020", "--proxy-headers", "--forwarded-allow-ips", "*"]

FROM base AS connector
COPY sap_connector/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY sap_connector/pg.py sap_connector/sap_client.py sap_connector/extract.py sap_connector/check_sap.py sap_connector/lake.py ./
# Made-up history. Only lake.py reads it, and only when LAKE_HISTORY is set.
COPY test_data/lake/sap_history.json.gz ./
USER app
CMD ["python", "extract.py"]
