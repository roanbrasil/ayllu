FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN apt-get update && apt-get install -y --no-install-recommends ruby nodejs && rm -rf /var/lib/apt/lists/*
COPY *.py *.json ./
COPY ayllu_core ayllu_core
COPY examples examples
RUN mkdir .state && chown 10001 .state
USER 10001
ENTRYPOINT ["python","fleet.py"]
