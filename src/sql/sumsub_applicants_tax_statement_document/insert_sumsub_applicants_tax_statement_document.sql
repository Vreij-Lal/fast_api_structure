INSERT INTO sumsub_applicants_tax_statement_document (
  applicant_id,
  doc_name,
  doc_id,
  source_image_id,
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
  :source_image_id,
  :path,
  :created_at,
  :created_by,
  :updated_at,
  :updated_by,
  :is_active,
  :crm_sync
);