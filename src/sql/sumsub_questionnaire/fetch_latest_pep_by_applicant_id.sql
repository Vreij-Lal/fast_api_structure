SELECT
  q.id             AS questionnaire_id,
  q.applicant_id   AS questionnaire_applicant_id,
  q.pep_status,
  a.external_user_id
FROM sumsub_questionnaire AS q
JOIN sumsub_applicants AS a
  ON a.applicant_id = q.applicant_id
WHERE a.is_active = 1
  AND q.is_active = 1
  AND q.applicant_id = :applicant_id
ORDER BY q.created_at DESC, q.id DESC
LIMIT 1;