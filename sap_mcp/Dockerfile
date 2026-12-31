# Build from the repository root:  docker build -f sap_mcp/Dockerfile -t sap-mcp:1.0.0 .
FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN useradd --create-home app
WORKDIR /app
COPY sap_mcp/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# extract.py holds the map of SAP fields. The SAP client is the same one the connector uses.
COPY sap_connector/sap_client.py sap_connector/extract.py sap_connector/pg.py sap_mcp/server.py ./
USER app
EXPOSE 8030
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8030"]
