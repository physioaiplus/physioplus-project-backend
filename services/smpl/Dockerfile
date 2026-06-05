
FROM python:3.10-slim

WORKDIR /app
COPY requirements.txt .

# Install build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    git \
    && rm -rf /var/lib/apt/lists/*

# Install CPU-only torch to save space and avoid nvidia-deps (IO Error fix)
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu
RUN pip install --no-cache-dir -r requirements.txt

# We need the SMPL models. They should be mounted or copied.
# Assuming they are in 'models' dir in context
# We need the SMPL models. They should be mounted or copied.
# Assuming they are in 'models' dir in context
COPY models models

COPY app/ app/
COPY main.py .

CMD ["python", "main.py"]
