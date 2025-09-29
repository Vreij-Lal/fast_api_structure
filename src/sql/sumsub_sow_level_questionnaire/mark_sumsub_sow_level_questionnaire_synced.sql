UPDATE sumsub_sow_level_questionnaire
SET crm_sync = 1, updated_at = NOW(3)
WHERE id = :id
  AND is_active = 1
;