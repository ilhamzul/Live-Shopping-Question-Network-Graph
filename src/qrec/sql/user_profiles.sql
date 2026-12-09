-- user_profiles: buyer profile snapshot at end_date. Map {user_profile_table}; use privacy-compliant fields only.
SELECT
  CAST(user_id AS BIGINT)                         AS user_id,
  gender                                          AS gender,
  CAST(age AS BIGINT)                             AS age,
  CAST(orders_365d AS BIGINT)                     AS orders_365d,
  CAST(avg_order_value_365d AS DOUBLE)            AS avg_order_value,
  city_tier                                       AS city_tier
FROM {user_profile_table}
WHERE dt = DATE '{end_date}'
