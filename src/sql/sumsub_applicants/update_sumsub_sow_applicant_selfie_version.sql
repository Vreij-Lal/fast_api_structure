UPDATE sumsub_applicants
SET
  event_type     = :event_type,
  review_status  = :review_status,
  review_result  = :review_result,
  created_at     = :created_at,
  phone_verification_status = :phone_verification_status,
  questionnaire_status = :questionnaire_status,
  identity_verification_status = :identity_verification_status,
  proof_of_residence_status = :proof_of_residence_status,
  selfie_status = :selfie_status,
  updated_at       = :updated_at,
  updated_by       = :updated_by,
  reject_labels    = :reject_labels
WHERE applicant_id = :applicant_id;