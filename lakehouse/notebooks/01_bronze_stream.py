# Databricks notebook source
from pyspark.sql import functions as F

EH_NAMESPACE = "evhns-risklens-8fvp4e"
EH_NAME = "decisions"
LAKE = "abfss://lake@strisklens8fvp4e.dfs.core.windows.net"
TARGET = "risklens.bronze.decisions_raw"
CHECKPOINT = f"{LAKE}/checkpoints/bronze_decisions"

# The listen-only key comes from the secret scope, never from the notebook text.
conn = dbutils.secrets.get(scope="risklens", key="eh-listen")
jaas = (
    "kafkashaded.org.apache.kafka.common.security.plain.PlainLoginModule required "
    f'username="$ConnectionString" password="{conn}";'
)

raw = (
    spark.readStream.format("kafka")
    .option("kafka.bootstrap.servers", f"{EH_NAMESPACE}.servicebus.windows.net:9093")
    .option("subscribe", EH_NAME)
    .option("kafka.security.protocol", "SASL_SSL")
    .option("kafka.sasl.mechanism", "PLAIN")
    .option("kafka.sasl.jaas.config", jaas)
    .option("kafka.group.id", "lakehouse")
    .option("kafka.request.timeout.ms", "60000")
    .option("kafka.session.timeout.ms", "30000")
    .option("startingOffsets", "earliest")
    .option("failOnDataLoss", "false")
    .load()
)

# Bronze keeps the raw JSON unchanged, plus where and when it came from.
bronze = raw.select(
    F.col("value").cast("string").alias("raw_json"),
    F.col("key").cast("string").alias("partition_key"),
    F.col("partition").alias("kafka_partition"),
    F.col("offset").alias("kafka_offset"),
    F.col("timestamp").alias("enqueued_time"),
    F.current_timestamp().alias("ingest_time"),
)

query = (
    bronze.writeStream.format("delta")
    .outputMode("append")
    .option("checkpointLocation", CHECKPOINT)
    .trigger(availableNow=True)
    .toTable(TARGET)
)
query.awaitTermination()

# COMMAND ----------

# MAGIC %sql
# MAGIC SELECT COUNT(*) AS rows, MIN(enqueued_time) AS first_event, MAX(enqueued_time) AS last_event
# MAGIC FROM risklens.bronze.decisions_raw