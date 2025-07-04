UPDATE applicants
SET
  phone_verification_status     = :phone_verification_status,
  questionnaire_status          = :questionnaire_status,
  identity_verification_status  = :identity_verification_status,
  proof_of_residence_status     = :proof_of_residence_status
WHERE applicant_id = :applicant_id;