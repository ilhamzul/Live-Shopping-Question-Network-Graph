-- products: item master with attributes and description (used to know which questions an item can get, and which the listing already answers).
SELECT
  CAST(item_id AS BIGINT)                         AS item_id,
  CAST(shop_id AS BIGINT)                         AS shop_id,
  item_name                                       AS name,
  level1_category                                 AS category,
  CAST(price AS DOUBLE)                           AS price,
  CAST(stock AS BIGINT)                           AS stock,
  attributes_json                                 AS attributes_json,
  description                                     AS description
FROM {item_table}
WHERE dt = DATE '{end_date}'
