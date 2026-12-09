-- live_chat: every comment in a livestream session.
-- Map {live_chat_table} to your live chat log table (needs a privacy review). Expected columns below; ref_item_id = item attached when the message is sent from a product card (Tanya).
SELECT
  CAST(message_id AS BIGINT)                      AS msg_id,
  CAST(session_id AS BIGINT)                      AS session_id,
  CAST(user_id AS BIGINT)                         AS user_id,
  CASE WHEN is_streamer = 1 THEN 'host' WHEN is_system = 1 THEN 'system' ELSE 'viewer' END AS role,
  CAST(to_unixtime(create_time) AS BIGINT)        AS ts,
  content                                         AS text,
  CAST(attached_item_id AS BIGINT)                AS ref_item_id
FROM {live_chat_table}
WHERE dt BETWEEN DATE '{start_date}' AND DATE '{end_date}'
