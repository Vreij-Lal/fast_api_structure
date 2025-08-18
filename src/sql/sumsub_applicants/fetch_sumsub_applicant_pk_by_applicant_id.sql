SELECT id
FROM sumsub_applicants
WHERE applicant_id = :applicant_id
  AND is_active = 1;