-- live_sessions: session metadata (session dimension).
SELECT
  CAST(session_id AS BIGINT)                      AS session_id,
  CAST(shop_id AS BIGINT)                         AS shop_id,
  CAST(to_unixtime(session_start_datetime) AS BIGINT) AS start_ts,
  CAST(to_unixtime(session_end_datetime) AS BIGINT)   AS end_ts
FROM {live_session_table}
WHERE dt BETWEEN DATE '{start_date}' AND DATE '{end_date}'
