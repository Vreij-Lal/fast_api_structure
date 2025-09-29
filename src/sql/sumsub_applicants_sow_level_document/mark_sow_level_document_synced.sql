UPDATE fastapi_db.sumsub_applicants_sow_level_document
SET crm_sync = 1, updated_at = NOW()
WHERE id = :id;