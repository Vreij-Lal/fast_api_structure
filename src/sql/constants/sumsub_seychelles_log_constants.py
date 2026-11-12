# Audit logs of the Seychelles flow: every request Sumsub sends us, and every
# request we send FXBO. One row per request, as many as arrive.
TABLE_SEYCHELLES_SUMSUB_REQUEST_LOG = "sumsub_seychelles_sumsub_request_log"
TABLE_SEYCHELLES_REQUEST_LOG = "sumsub_seychelles_request_log"

COL_ID = "id"
COL_APPLICANT_ID = "applicant_id"
COL_CREATED_AT = "created_at"  # UTC

# Sumsub -> us: the request body as received (its "type" says what it is).
COL_PAYLOAD = "payload"

# Us -> out (FXBO): where it went, what it was for (e.g. "sync Seychelles Tier
# 2 Verified Trader", "upload document: Passport"), and the request itself.
COL_DESTINATION = "destination"
COL_PURPOSE = "purpose"
COL_ACTION = "action"
COL_METHOD = "method"
COL_URL = "url"
COL_REQUEST_BODY = "request_body"
COL_RESPONSE_STATUS = "response_status"
COL_RESPONSE_BODY = "response_body"
