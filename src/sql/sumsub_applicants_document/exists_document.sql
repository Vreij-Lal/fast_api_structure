SELECT id
FROM sumsub_applicants_document
WHERE applicant_id = :applicant_id
  AND sumsub_resource_id = :sumsub_resource_id
LIMIT 1;