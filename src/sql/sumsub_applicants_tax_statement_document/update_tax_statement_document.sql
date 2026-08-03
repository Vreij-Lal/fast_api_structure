UPDATE fastapi_db.sumsub_applicants_tax_statement_document
SET crm_sync = 1, updated_at = NOW()
WHERE id = :id;