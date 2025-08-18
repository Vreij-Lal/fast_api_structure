SELECT
  a.applicant_id,
  a.external_user_id,
  a.review_result,
  a.reject_labels
FROM sumsub_applicants AS a
WHERE a.applicant_id = :applicant_id
  AND a.is_active = 1;
