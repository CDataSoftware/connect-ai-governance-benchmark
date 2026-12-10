FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY server.py .
ENV RULE_MCP_HOST=0.0.0.0
CMD ["python", "server.py"]
