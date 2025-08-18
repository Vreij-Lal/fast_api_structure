UPDATE sumsub_questionnaire
SET    crm_sync   = 1,
       updated_at = NOW()
WHERE  id = :id;
