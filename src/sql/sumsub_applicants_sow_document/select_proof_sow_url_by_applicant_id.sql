SELECT
  proof_sow_url
FROM sumsub_questionnaire
WHERE applicant_id = :applicant_id
  AND is_active = 1
LIMIT 1;