# Clean, standardized environment for judges: builds the factory and replays the
# recorded run offline (no API key). Harbor checks need Docker on the host.
FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates \
 && rm -rf /var/lib/apt/lists/*
RUN git config --global user.email "factory@example.com" \
 && git config --global user.name "Task Factory"
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
CMD ["python", "-m", "taskfactory", "run", "--provider", "replay", "--run-id", "docker-run"]
