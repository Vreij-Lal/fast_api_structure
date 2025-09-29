INSERT INTO sumsub_applicants_sow_level_document (
  applicant_id,
  doc_name,
  doc_id,
  path,
  created_at,
  created_by,
  updated_at,
  updated_by,
  is_active,
  crm_sync
) VALUES (
  :applicant_id,
  :doc_name,
  :doc_id,
  :path,
  :created_at,
  :created_by,
  :updated_at,
  :updated_by,
  :is_active,
  :crm_sync
);