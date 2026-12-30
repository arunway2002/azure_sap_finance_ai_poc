# One image for the API, the MCP server and the jobs. Build from the repository root:
#   docker build -f backend/Dockerfile -t invoice-backend:1.0.0 .
FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app/backend:/app/sap_connector PROJECT_FILES=/app
RUN useradd --create-home app && mkdir /data && chown app /data
WORKDIR /app
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/invoice_app backend/invoice_app
COPY sap_connector/pg.py sap_connector/sap_client.py sap_connector/extract.py sap_connector/
COPY database database
COPY test_data/policies test_data/policies
USER app
EXPOSE 8000
CMD ["uvicorn", "invoice_app.api:app", "--host", "0.0.0.0", "--port", "8000"]
