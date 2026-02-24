FROM apache/airflow:2.10.5-python3.10

USER root

# System deps needed by the project (e.g., LightGBM runtime)
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 \
    git \
    && rm -rf /var/lib/apt/lists/*

# Create an isolated venv for the project deps so we don't pollute Airflow's env
# Create it as root (since /opt is root-owned), then hand ownership to airflow.
RUN python -m venv /opt/m5_venv && \
    /opt/m5_venv/bin/pip install --no-cache-dir --upgrade pip && \
    chown -R airflow:$(id -g airflow) /opt/m5_venv

USER airflow

# Install project requirements into the venv
COPY requirements.txt /tmp/requirements.txt
RUN /opt/m5_venv/bin/pip install --no-cache-dir -r /tmp/requirements.txt

# Quick sanity import (keeps build failures obvious)
RUN /opt/m5_venv/bin/python -c "import lightgbm; print('Project deps OK')"
