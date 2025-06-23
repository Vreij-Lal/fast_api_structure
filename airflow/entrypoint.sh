#!/usr/bin/env bash
set -e

rm -f /opt/airflow/airflow.db

airflow db migrate

airflow users create \
    --username admin \
    --firstname Admin \
    --lastname User \
    --role Admin \
    --email admin@example.com \
    --password admin || true


exec airflow webserver
