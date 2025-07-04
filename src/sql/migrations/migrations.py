import src.sql.constants.applicant_constants as applicant

# Migration DDLs
users = f"""
CREATE TABLE IF NOT EXISTS `users` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `username` VARCHAR(100) NOT NULL,
    `email` VARCHAR(255) NOT NULL UNIQUE,
    `is_active` TINYINT(1) DEFAULT 1
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
"""

audit_logs = f"""
CREATE TABLE IF NOT EXISTS `audit_logs` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `event_type` VARCHAR(100) NOT NULL,
    `event_data` TEXT,
    `created_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
"""

applicants_table = f"""
CREATE TABLE IF NOT EXISTS `{applicant.TABLE_APPLICANTS}` (
  `{applicant.COL_ID}` INT NOT NULL AUTO_INCREMENT,
  `{applicant.COL_APPLICANT_ID}` CHAR(24) NOT NULL COMMENT 'External applicantId',
  `{applicant.COL_INSPECTION_ID}` CHAR(24) NULL,
  `{applicant.COL_CORRELATION_ID}` VARCHAR(255) NULL,
  `{applicant.COL_EXTERNAL_USER_ID}` VARCHAR(255) NOT NULL,
  `{applicant.COL_LEVEL_NAME}` VARCHAR(100) NULL,
  `{applicant.COL_EVENT_TYPE}` ENUM('applicantCreated','applicantReviewed') NOT NULL,
  `{applicant.COL_REVIEW_STATUS}` VARCHAR(50) NULL,
  `{applicant.COL_REVIEW_RESULT}` VARCHAR(50) NULL,
  `{applicant.COL_CREATED_AT}` DATETIME(3) NOT NULL,
  `{applicant.COL_CLIENT_ID}` VARCHAR(255) NULL,
  `{applicant.COL_SANDBOX_MODE}` TINYINT(1) NOT NULL DEFAULT 0,
  `{applicant.COL_PHONE_VERIFICATION_STATUS}` VARCHAR(50) NULL,
  `{applicant.COL_QUESTIONNAIRE_STATUS}` VARCHAR(50) NULL,
  `{applicant.COL_IDENTITY_VERIFICATION_STATUS}` VARCHAR(50) NULL,
  `{applicant.COL_PROOF_OF_RESIDENCE_STATUS}` VARCHAR(50) NULL,
  PRIMARY KEY (`{applicant.COL_ID}`),
  UNIQUE KEY `uq_applicants_applicant_id` (`{applicant.COL_APPLICANT_ID}`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
"""
