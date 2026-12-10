FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY server.py .

# Nunca corre como root y solo escucha en loopback (ver server.py).
RUN useradd --no-create-home --uid 10001 mcp
USER mcp

EXPOSE 5050

CMD ["python", "server.py"]
