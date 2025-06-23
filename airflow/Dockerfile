FROM apache/airflow:2.8.3-python3.11
USER root
RUN apt-get update && apt-get install -y \
    gcc \
    default-libmysqlclient-dev \
    pkg-config \
    curl \
    && rm -rf /var/lib/apt/lists/*

USER airflow
COPY requirements.txt /requirements.txt
RUN pip install --no-cache-dir -r /requirements.txt
COPY entrypoint.sh /opt/airflow/entrypoint.sh
USER root
RUN chmod +x /opt/airflow/entrypoint.sh
USER airflow
WORKDIR /opt/airflow
ENTRYPOINT ["/opt/airflow/entrypoint.sh"]
CMD ["webserver"]
