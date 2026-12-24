FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN apt-get update && apt-get install -y --no-install-recommends ruby nodejs && rm -rf /var/lib/apt/lists/*
COPY LICENSE NOTICE policy.json ./
COPY ayllu_core ayllu_core
COPY examples examples
RUN mkdir .state && chown 10001 .state
USER 10001
ENTRYPOINT ["python","-m","ayllu_core","fleet"]
