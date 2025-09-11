SELECT
  d.id,
  d.applicant_id,
  d.doc_name,
  d.doc_id,
  d.path,
  d.is_active,
  CAST(d.crm_sync AS UNSIGNED) AS crm_sync
FROM fastapi_db.sumsub_applicants_sow_document AS d
WHERE d.applicant_id = :app_id
  AND d.is_active = 1
  AND d.doc_id = 52
ORDER BY IFNULL(d.updated_at, d.created_at) DESC
LIMIT 1;