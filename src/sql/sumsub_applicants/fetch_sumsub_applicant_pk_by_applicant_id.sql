SELECT q.id
FROM sumsub_questionnaire q
JOIN sumsub_applicants a ON q.applicant_id = a.applicant_id
WHERE a.applicant_id = :applicant_id
  AND a.is_active = 1
  AND q.is_active = 1
  AND (q.crm_sync = 0 OR q.crm_sync IS NULL)
ORDER BY q.created_at ASC;