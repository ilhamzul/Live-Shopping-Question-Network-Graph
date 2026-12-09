-- live_session_items: the product bag of each session and the number viewers see ("No.13").
-- Map {live_session_item_table} to your session product-bag table.
SELECT
  CAST(session_id AS BIGINT)                      AS session_id,
  CAST(item_id AS BIGINT)                         AS item_id,
  CAST(display_index AS BIGINT)                   AS display_no
FROM {live_session_item_table}
WHERE dt BETWEEN DATE '{start_date}' AND DATE '{end_date}'
