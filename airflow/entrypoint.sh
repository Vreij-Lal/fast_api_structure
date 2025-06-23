#!/usr/bin/env bash
set -e

sudo chown -R airflow:airflow /opt/airflow || true

sleep 2

if [[ "$1" == "webserver" ]]; then
  rm -f /opt/airflow/airflow.db
  
  echo "🔧 Initializing Airflow database..."
  airflow db init

  echo "👤 Creating admin user..."
  airflow users delete --username admin 2>/dev/null || true
  airflow users create \
      --username admin \
      --firstname Admin \
      --lastname User \
      --role Admin \
      --email admin@example.com \
      --password admin
  
  echo "✅ Verifying user creation..."
  airflow users list
  
  echo "🚀 Starting Airflow Webserver..."
  exec airflow webserver
  
elif [[ "$1" == "scheduler" ]]; then
  echo "⏳ Waiting for webserver to initialize database..."
  sleep 30
  
  while [ ! -f /opt/airflow/airflow.db ]; do
    echo "⏳ Waiting for database to be ready..."
    sleep 5
  done
  
  echo "⏳ Starting Airflow Scheduler..."
  exec airflow scheduler
  
else
  echo "❓ Unknown command: $1"
  exit 1
fi