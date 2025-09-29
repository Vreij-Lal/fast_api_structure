INSERT INTO sow_level_applicants (
  daman_2025_applicant_id,
  is_ongoing,
  created_at,
  created_by,
  updated_at,
  updated_by,
  is_active
) VALUES (
  :daman_2025_applicant_id,
  :is_ongoing,
  :created_at,
  :created_by,
  :updated_at,
  :updated_by,
  :is_active
)
ON DUPLICATE KEY UPDATE
  is_ongoing = VALUES(is_ongoing),
  updated_at  = VALUES(updated_at),
  updated_by  = VALUES(updated_by),
  is_active   = VALUES(is_active);
