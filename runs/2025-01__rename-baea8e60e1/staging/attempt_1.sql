
    WITH base AS (
      SELECT CAST("tpep_pickup_datetime" AS TIMESTAMP) AS pickup_ts, CAST(CAST("pickup_location_id" AS DOUBLE) AS INTEGER) AS pickup_zone_id,
             CAST(CAST("payment_type" AS DOUBLE) AS INTEGER) AS payment_type, CAST("fare_amount" AS DOUBLE) AS fare_amount,
             CAST("extra" AS DOUBLE) AS extra, CAST("tip_amount" AS DOUBLE) AS tip_amount, CAST("total_amount" AS DOUBLE) AS total_amount,
             (CASE WHEN CAST("total_amount" AS DOUBLE) IS NULL OR abs(coalesce(CAST("fare_amount" AS DOUBLE),0) + coalesce(CAST("extra" AS DOUBLE),0) + coalesce(CAST("tip_amount" AS DOUBLE),0)) <= abs((CAST("total_amount" AS DOUBLE) - (coalesce(CAST("mta_tax" AS DOUBLE),0) + coalesce(CAST("tolls_amount" AS DOUBLE),0) + coalesce(CAST("improvement_surcharge" AS DOUBLE),0) + coalesce(CAST("congestion_surcharge" AS DOUBLE),0) + coalesce(CAST("AIRPORT_FEE" AS DOUBLE),0) + coalesce(CAST("cbd_congestion_fee" AS DOUBLE),0)))) THEN (coalesce(CAST("fare_amount" AS DOUBLE),0) + coalesce(CAST("extra" AS DOUBLE),0) + coalesce(CAST("tip_amount" AS DOUBLE),0)) ELSE (CAST("total_amount" AS DOUBLE) - (coalesce(CAST("mta_tax" AS DOUBLE),0) + coalesce(CAST("tolls_amount" AS DOUBLE),0) + coalesce(CAST("improvement_surcharge" AS DOUBLE),0) + coalesce(CAST("congestion_surcharge" AS DOUBLE),0) + coalesce(CAST("AIRPORT_FEE" AS DOUBLE),0) + coalesce(CAST("cbd_congestion_fee" AS DOUBLE),0))) END) AS revenue, (coalesce(CAST("fare_amount" AS DOUBLE),0) + coalesce(CAST("extra" AS DOUBLE),0) + coalesce(CAST("tip_amount" AS DOUBLE),0)) AS components_revenue
      FROM src),
    tagged AS (
      SELECT *, CASE
        WHEN pickup_ts IS NULL OR pickup_ts < TIMESTAMP '2025-01-01' OR pickup_ts >= TIMESTAMP '2025-02-01' THEN 'outside_month'
        WHEN pickup_zone_id IS NULL OR payment_type IS NULL THEN 'null_key'
        WHEN fare_amount IS NULL OR extra IS NULL OR tip_amount IS NULL THEN 'null_revenue'
        ELSE NULL END AS excluded_reason
      FROM base)
    SELECT t.pickup_zone_id, z.Borough AS borough, z.Zone AS zone, t.payment_type,
           CASE t.payment_type WHEN 0 THEN 'Flex Fare' WHEN 1 THEN 'Credit card' WHEN 2 THEN 'Cash' WHEN 3 THEN 'No charge' WHEN 4 THEN 'Dispute' WHEN 5 THEN 'Unknown' WHEN 6 THEN 'Voided trip' ELSE 'Unmapped code ' || t.payment_type END AS payment_label,
           count(*) AS trips,
           round(sum(t.revenue), 2) AS revenue,
           round(sum(t.fare_amount), 2) AS fare_amount, round(sum(t.extra), 2) AS extra,
           round(sum(t.tip_amount), 2) AS tip_amount,
           round(sum(t.revenue - t.components_revenue), 2) AS reconciliation_adj,
           round(sum(coalesce(t.total_amount, 0)), 2) AS total_amount
    FROM tagged t LEFT JOIN zones z ON z.LocationID = t.pickup_zone_id
    WHERE t.excluded_reason IS NULL 
    GROUP BY ALL ORDER BY t.pickup_zone_id, t.payment_type