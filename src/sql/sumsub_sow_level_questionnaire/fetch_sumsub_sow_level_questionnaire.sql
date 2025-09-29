SELECT
  q.id AS questionnaire_id,
  q.applicant_id AS questionnaire_applicant_id,
  q.source_of_funds,
  q.sow_details,
  q.sectionb_preferred_currency,
  q.total_net_worth_usd,
  q.breakdown_employment_earnings,
  q.breakdown_preferred_currency,
  q.breakdown_employment_earn_t7li2,
  q.breakdown_investment_portfolio,
  q.breakdown_business_ventures,
  q.breakdown_real_estate_holdings,
  q.breakdown_other,
  q.occupation_profession,
  q.salary_per_annum,
  q.employer_name,
  q.attached_document,
  q.declaration,
  q.crm_sync,
  a.external_user_id
FROM sumsub_sow_level_questionnaire q
JOIN sumsub_applicants a
  ON a.applicant_id = q.applicant_id
WHERE q.id = :id
  AND q.is_active = 1
  AND a.is_active = 1
LIMIT 1;
