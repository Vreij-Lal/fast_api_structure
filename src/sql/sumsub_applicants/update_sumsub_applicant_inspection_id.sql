UPDATE sumsub_applicants
SET inspection_id = :inspection_id,
    updated_at    = :updated_at,
    updated_by    = :updated_by
WHERE applicant_id = :applicant_id;