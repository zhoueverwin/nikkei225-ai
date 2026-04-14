FROM python:3.12-slim

WORKDIR /app

# Install Node.js for frontend build
RUN apt-get update && apt-get install -y curl && \
    curl -fsSL https://deb.nodesource.com/setup_20.x | bash - && \
    apt-get install -y nodejs && \
    apt-get clean && rm -rf /var/lib/apt/lists/*

# Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN pip install --no-cache-dir fastapi uvicorn slowapi sse-starlette

# Frontend build
COPY web/package.json web/package-lock.json* web/
RUN cd web && npm install

COPY web/ web/
RUN cd web && npm run build

# Copy Python source
COPY config.py nikkei225_list.py server.py ./
COPY pipeline/ pipeline/
COPY *.py ./

# Create data directory for SQLite
RUN mkdir -p /data/nikkei225-ai/data

# Environment
ENV PYTHONUNBUFFERED=1
ENV PORT=8000

EXPOSE 8000

CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8000"]
