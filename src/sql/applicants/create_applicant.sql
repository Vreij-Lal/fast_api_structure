INSERT INTO applicants (
  applicant_id,
  external_user_id,
  client_id,
  sandbox_mode,
  inspection_id,
  correlation_id,
  level_name,
  event_type,
  created_at,
  review_status,
  review_result
) VALUES (
  :applicant_id,
  :external_user_id,
  :client_id,
  :sandbox_mode,
  :inspection_id,
  :correlation_id,
  :level_name,
  :event_type,
  :created_at,
  :review_status,
  :review_result
)
ON DUPLICATE KEY UPDATE
  external_user_id = VALUES(external_user_id),
  client_id        = VALUES(client_id),
  sandbox_mode     = VALUES(sandbox_mode),
  inspection_id    = VALUES(inspection_id),
  correlation_id   = VALUES(correlation_id),
  level_name       = VALUES(level_name),
  event_type       = VALUES(event_type),
  created_at       = VALUES(created_at),
  review_status    = VALUES(review_status),
  review_result    = VALUES(review_result);