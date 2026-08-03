SELECT
  id,
  applicant_id,
  doc_type,
  doc_subtype,
  sumsub_resource_id,
  doc_name,
  review_answer,
  path,
  crm_sync,
  is_active
FROM sumsub_applicants_document
WHERE applicant_id = :applicant_id
  AND is_active = 1
  AND COALESCE(crm_sync, 0) = 0;