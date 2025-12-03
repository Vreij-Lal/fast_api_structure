SELECT
  a.level_name
FROM sumsub_applicants AS a
WHERE a.applicant_id = :applicant_id;