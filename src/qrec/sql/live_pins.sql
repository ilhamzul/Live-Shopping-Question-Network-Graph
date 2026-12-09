-- live_pins: host shows/pins an item. Map {live_pin_table} to your pin start/end tracking events.
-- One row per pin interval.
SELECT
  CAST(session_id AS BIGINT)                      AS session_id,
  CAST(item_id AS BIGINT)                         AS item_id,
  CAST(to_unixtime(pin_start_time) AS BIGINT)     AS pin_ts,
  CAST(to_unixtime(pin_end_time) AS BIGINT)       AS unpin_ts
FROM {live_pin_table}
WHERE dt BETWEEN DATE '{start_date}' AND DATE '{end_date}'
