# Databricks notebook source
from delta.tables import DeltaTable
from pyspark.sql import functions as F

# COMMAND ----------

LAKE = "abfss://lake@strisklens8fvp4e.dfs.core.windows.net"
BRONZE = "risklens.bronze.decisions_raw"
SILVER = "risklens.silver.decisions"
QUARANTINE = "risklens.silver.decisions_quarantine"
CHECKPOINT = f"{LAKE}/checkpoints/silver_decisions"



# COMMAND ----------

# The decision event contract (same shape as DecisionEvent in src/risklens/common/schemas.py).
# Times are read as strings and converted later, so one odd format cannot null the whole row.
EVENT_SCHEMA = """
  transaction STRUCT<
    schema_version: STRING, 
    transaction_id: STRING, 
    event_time: STRING,
    account_id: STRING, 
    card_token: STRING, 
    merchant_id: STRING,
    merchant_category: STRING, 
    amount: DOUBLE, 
    currency: STRING, 
    channel: STRING,
    device_id: STRING, 
    ip_country: STRING, 
    home_country: STRING, 
    region: STRING,
    is_first_time_merchant: BOOLEAN>,
    
  features STRUCT<
    attempts_1m: INT, attempts_5m: INT, attempts_60m: INT,
    distinct_merchants_device_60m: INT, amount_over_avg: DOUBLE,
    first_seen_device: BOOLEAN, country_mismatch: BOOLEAN, impossible_travel: BOOLEAN>,
  decision STRUCT<
    decision: STRING, score: DOUBLE, reason_codes: ARRAY<STRING>,
    rules_fired: ARRAY<STRING>, model_version: STRING, degraded: BOOLEAN,
    latency_ms: DOUBLE>,
  decided_at STRING
"""

# COMMAND ----------

parsed = (
    spark.readStream.table(BRONZE)\
    .withColumn("e", F.from_json("raw_json", EVENT_SCHEMA))\
    .withColumn(
        "failure_reason",
        F.when(F.col("e").isNull() | F.col("e.transaction").isNull(), "invalid_json")
        .when(F.col("e.transaction.transaction_id").isNull(), "missing_transaction_id")
        .when(~(F.col("e.transaction.amount") > 0) | F.col("e.transaction.amount").isNull(),
              "non_positive_amount")
        .when(~F.col("e.decision.decision").isin("approve", "step_up", "decline")
              | F.col("e.decision.decision").isNull(), "bad_decision_value"),
    )
)

# COMMAND ----------

def write_batch(batch_df , batch_id):
    session = batch_df.sparkSession

    good = (
        batch_df.filter(F.col("Failure_reason").isNull())\
            .select(F.col("e.transaction.transaction_id").alias("transaction_id"),
            F.to_timestamp("e.transaction.event_time").alias("event_time"),
            "e.transaction.account_id",
            "e.transaction.card_token",
            "e.transaction.merchant_id",
            "e.transaction.merchant_category",
            "e.transaction.amount",
            "e.transaction.currency",
            "e.transaction.channel",
            "e.transaction.device_id",
            "e.transaction.ip_country",
            "e.transaction.home_country",
            "e.transaction.region",
            "e.transaction.is_first_time_merchant",
            "e.features.*",
            "e.decision.decision",
            "e.decision.score",
            "e.decision.reason_codes",
            "e.decision.rules_fired",
            "e.decision.model_version",
            "e.decision.degraded",
            "e.decision.latency_ms",
            F.to_timestamp("e.decided_at").alias("decided_at"),
            "kafka_partition",
            "kafka_offset",
            "enqueued_time",
            F.current_timestamp().alias("silver_loaded_at"),)
            .dropDuplicates(["transaction_id"])
    )

    bad = batch_df.filter(F.col("failure_reason").isNotNull()).select(
        "raw_json",
        "failure_reason",
        "kafka_partition",
        "kafka_offset",
        "enqueued_time",
        F.current_timestamp().alias("quarantined_at"),
    )

    if session.catalog.tableExists(SILVER):
        (
            DeltaTable.forName(session, SILVER).alias("t")
            .merge(good.alias("s"), "t.transaction_id = s.transaction_id")
            .whenNotMatchedInsertAll()  # matched rows: do nothing (idempotent)
            .execute()
        )
    else:
        good.write.format("delta").saveAsTable(SILVER)

    bad.write.format("delta").mode("append").saveAsTable(QUARANTINE)


query = (
    parsed.writeStream.foreachBatch(write_batch)
    .option("checkpointLocation", CHECKPOINT)
    .trigger(availableNow=True)
    .start()
)
query.awaitTermination()

# COMMAND ----------

# MAGIC %sql
# MAGIC SELECT
# MAGIC   (SELECT COUNT(*) FROM risklens.bronze.decisions_raw)                AS bronze_rows,
# MAGIC   (SELECT COUNT(*) FROM risklens.silver.decisions)                    AS silver_rows,
# MAGIC   (SELECT COUNT(*) FROM risklens.silver.decisions_quarantine)         AS quarantined_rows,
# MAGIC   (SELECT COUNT(*) - COUNT(DISTINCT get_json_object(raw_json, '$.transaction.transaction_id'))
# MAGIC      FROM risklens.bronze.decisions_raw)                              AS duplicate_rows