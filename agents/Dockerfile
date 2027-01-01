# The supervisor. Build from the repository root:  docker build -f agents/Dockerfile -t invoice-supervisor:1.0.0 .
FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1
RUN useradd --create-home app
WORKDIR /app
COPY agents/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY sap_connector/pg.py agents/team.py agents/store.py agents/workers.py agents/genie.py agents/graph.py agents/main.py ./
USER app
EXPOSE 8088
CMD ["python", "main.py"]
