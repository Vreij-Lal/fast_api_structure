SELECT
    q.*,
    a.review_result,
    a.questionnaire_status,
    a.external_user_id
FROM   sumsub_questionnaire AS q
JOIN   sumsub_applicants AS a ON q.applicant_id = a.applicant_id
WHERE  q.id = :id
  AND  q.is_active = 1
  AND  a.is_active  = 1;