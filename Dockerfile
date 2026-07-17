# FROM videosdk/agent-runtime:py3.12
# WORKDIR /app
# COPY requirements.txt .
# RUN pip install --no-cache-dir --upgrade -r requirements.txt
# COPY agent.py .
# CMD ["python", "agent.py"]


FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade -r requirements.txt
COPY agent.py .
COPY prompts.py .
COPY language_detection.py .
COPY util.py .
COPY costing.py .
CMD ["python", "-u", "agent.py"]