SELECT
  id,
  applicant_id,
  doc_name,
  doc_id,
  path,
  crm_sync,
  is_active
FROM sumsub_applicants_sow_level_document
WHERE applicant_id = :app_id
  AND is_active = 1
;