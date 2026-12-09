-- atc_events: add-to-cart events (all surfaces; session_id set when the ATC happened inside a live).
-- Map {atc_table} to your add-to-cart tracking table.
SELECT
  CAST(user_id AS BIGINT)                         AS user_id,
  CAST(item_id AS BIGINT)                         AS item_id,
  CAST(to_unixtime(atc_event_datetime) AS BIGINT) AS ts,
  CAST(session_id AS BIGINT)                      AS session_id
FROM {atc_table}
WHERE dt BETWEEN DATE '{start_date}' AND DATE '{end_date}'
