-- private_chat: buyer <-> seller chat. mentioned_item_id = product card shared in the message.
-- Map {private_chat_table} to your buyer-seller chat table (needs a privacy review; text is masked again in qrec.clean).
SELECT
  CAST(message_id AS BIGINT)                      AS msg_id,
  CAST(conversation_id AS BIGINT)                 AS conversation_id,
  CAST(shop_id AS BIGINT)                         AS shop_id,
  CAST(buyer_user_id AS BIGINT)                   AS user_id,
  CASE WHEN from_user_id = buyer_user_id THEN 'buyer' ELSE 'seller' END AS sender,
  CAST(to_unixtime(create_time) AS BIGINT)        AS ts,
  content                                         AS text,
  CAST(item_card_item_id AS BIGINT)               AS mentioned_item_id
FROM {private_chat_table}
WHERE dt BETWEEN DATE '{start_date}' AND DATE '{end_date}'
