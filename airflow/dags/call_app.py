from airflow import DAG
from airflow.operators.python import PythonOperator
from datetime import datetime
import requests
import sqlite3


def call_app():
    """Call the app and save the result to SQLite, then print with its ID."""
    url = "http://fastapi:8000/airflow-health"

    try:
        response = requests.get(url, timeout=5)
        response.raise_for_status()
        result = response.text.strip()

        db_file = "/opt/airflow/app_call_logs.db"
        conn = sqlite3.connect(db_file)
        cursor = conn.cursor()

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS app_call_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                response TEXT,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );
        """
        )
        cursor.execute("INSERT INTO app_call_logs (response) VALUES (?)", (result,))
        conn.commit()
        inserted_id = cursor.lastrowid
        conn.close()
        print(f"{result} {inserted_id}")

    except Exception as e:
        print(f"[call_app] ❌ Error calling app or writing to database: {e}")


with DAG(
    dag_id="call_app",
    description="Call the app every minute and save result to SQLite",
    start_date=datetime(2023, 1, 1),
    schedule_interval="*/1 * * * *",
    catchup=False,
    tags=["app", "healthcheck"],
) as dag:
    call_app_task = PythonOperator(
        task_id="call_app_task",
        python_callable=call_app,
    )
