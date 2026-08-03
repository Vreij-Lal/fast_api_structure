SELECT
  tax_statement_url
FROM sumsub_questionnaire
WHERE applicant_id = :applicant_id
  AND is_active = 1
ORDER BY created_at DESC
LIMIT 1;