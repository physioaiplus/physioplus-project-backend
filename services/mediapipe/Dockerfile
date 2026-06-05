
FROM python:3.10-slim

WORKDIR /app

# Install system dependencies for OpenCV/MediaPipe
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 \
    libgles2 \
    libegl1 \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ app/
COPY main.py .

# Models (should be downloaded by code or baked in? Code downloads it)
# We can create the dir
RUN mkdir -p /models

# Run as worker
CMD ["python", "main.py"]
