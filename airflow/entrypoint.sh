#!/usr/bin/env bash
set -e

# Always migrate database
rm -f /opt/airflow/airflow.db
airflow db migrate

# Always create the admin user if not exists
airflow users create \
    --username admin \
    --firstname Admin \
    --lastname User \
    --role Admin \
    --email admin@example.com \
    --password admin || true

# Check first argument
if [[ "$1" == "webserver" ]]; then
  echo "🚀 Starting Airflow Webserver..."
  exec airflow webserver
elif [[ "$1" == "scheduler" ]]; then
  echo "⏳ Starting Airflow Scheduler..."
  exec airflow scheduler
else
  echo "❓ Unknown command: $1"
  exit 1
fi
