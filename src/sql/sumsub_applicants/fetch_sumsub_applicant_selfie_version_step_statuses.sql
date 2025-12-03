SELECT
  a.id,
  a.external_user_id,
  a.phone_verification_status,
  a.questionnaire_status,
  a.identity_verification_status,
  a.proof_of_residence_status,
  a.selfie_status,
  a.review_result
FROM sumsub_applicants AS a
WHERE a.id = :id
  AND a.is_active = 1;