# Base Image
FROM python:3.10-slim

# System Dependencies (Minimal)
# libgomp1 is often needed for LightGBM/NumPy multithreading
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 \
    git \
    && rm -rf /var/lib/apt/lists/*

# Workdir
WORKDIR /app

# Reproducible build: pin pip/setuptools/wheel to stabilize dependency installs and prevent distutils shim warnings.
RUN python -m pip install --no-cache-dir --upgrade \
    pip==25.3 \
    setuptools==80.10.1 \
    wheel==0.46.3

# Dependencies (Cache Friendly)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Post-install check
RUN python -c "import lightgbm; print('LightGBM installed')"

# Copy Code
COPY . .

# Default Command (Help)
CMD ["python", "-m", "src.cli", "--help"]
