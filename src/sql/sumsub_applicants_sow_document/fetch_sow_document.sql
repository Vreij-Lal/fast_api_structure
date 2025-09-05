SELECT
  id,
  applicant_id,
  doc_name,
  doc_id,
  path,
  CAST(crm_sync AS UNSIGNED) AS crm_sync,
  CAST(is_active AS UNSIGNED) AS is_active
FROM sumsub_applicants_sow_document
WHERE applicant_id = :app_id
  AND doc_id = 52
LIMIT 1;