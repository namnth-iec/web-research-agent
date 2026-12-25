FROM python:3.12-slim

# Font DejaVu (thường, đậm, nghiêng) cho PDF tiếng Việt có dấu (services/report_export.py)
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core fonts-dejavu-extra \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .

# 0.0.0.0 chỉ trong mạng compose: cổng 9004 không publish ra host, chỉ cloudflared gọi vào
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "9004"]
