INSERT INTO sumsub_seychelles_request_log (
  applicant_id,
  destination,
  purpose,
  action,
  method,
  url,
  request_body,
  response_status,
  response_body,
  created_at
) VALUES (
  :applicant_id,
  :destination,
  :purpose,
  :action,
  :method,
  :url,
  :request_body,
  :response_status,
  :response_body,
  :created_at
);