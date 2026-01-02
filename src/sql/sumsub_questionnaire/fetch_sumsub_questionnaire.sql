SELECT
  q.id                           AS questionnaire_id,
  q.applicant_id                 AS questionnaire_applicant_id,
  q.residential_address,
  q.pep_status,
  q.employment_status,
  q.industry,
  q.gross_annual_income,
  q.net_asset_value,
  q.expected_investment,
  q.source_of_wealth,
  q.proof_sow_url,
  q.fx_knowledge,
  q.net_assets_over_1_1m,
  q.accredited,
  q.employee_of_licensed_body,
  q.classified_professional,
  q.classified_ordinary,
  q.fx_cfd_knowledge_level,
  q.cfd_trade_frequency,
  q.occupation_finance_background,
  q.cfd_appropriate,
  q.cfd_inappropriate,
  q.us_taxpayer,
  q.us_tin,
  q.other_country_tax,
  q.country_of_tax_residency,
  q.other_country_tax_number,
  q.account_currency,
  q.client_declaration_agree,
  q.place_of_birth,
  CAST(q.crm_sync AS UNSIGNED)   AS crm_sync,
  a.external_user_id,
  a.review_result,
  a.questionnaire_status
FROM sumsub_questionnaire AS q
JOIN sumsub_applicants AS a
  ON a.applicant_id = q.applicant_id
WHERE a.is_active = 1
  AND q.is_active = 1
  AND q.id = :id;