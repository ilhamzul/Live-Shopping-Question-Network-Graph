-- orders: live order lines (order x item) with live-session attribution.
-- Map {orders_table}; join your order status table to fill status (completed / cancelled / returned).
SELECT
  CAST(order_id AS BIGINT)                        AS order_id,
  CAST(buyer_user_id AS BIGINT)                   AS user_id,
  CAST(item_id AS BIGINT)                         AS item_id,
  CAST(to_unixtime(order_datetime) AS BIGINT)     AS ts,
  CAST(gmv AS DOUBLE)                             AS gmv,
  'completed'                                     AS status,
  CAST(session_id AS BIGINT)                      AS session_id
FROM {orders_table}
WHERE dt BETWEEN DATE '{start_date}' AND DATE '{end_date}'
