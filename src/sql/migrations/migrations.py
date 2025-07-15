import src.sql.constants.sumsub_applicants_constants as applicant

sumsub_applicants_table = f"""
CREATE TABLE IF NOT EXISTS `{applicant.TABLE_SUMSUB_APPLICANTS}` (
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
  `{applicant.COL_CREATED_BY}` INT            NULL,
  `{applicant.COL_UPDATED_AT}` DATETIME(3)    NULL,
  `{applicant.COL_UPDATED_BY}` INT            NULL,
  `{applicant.COL_IS_ACTIVE}` TINYINT(1)      NOT NULL DEFAULT 1,
  `{applicant.COL_CLIENT_ID}` VARCHAR(255) NULL,
  `{applicant.COL_SANDBOX_MODE}` TINYINT(1) NOT NULL DEFAULT 0,
  `{applicant.COL_PHONE_VERIFICATION_STATUS}` VARCHAR(50) NULL,
  `{applicant.COL_QUESTIONNAIRE_STATUS}` VARCHAR(50) NULL,
  `{applicant.COL_IDENTITY_VERIFICATION_STATUS}` VARCHAR(50) NULL,
  `{applicant.COL_PROOF_OF_RESIDENCE_STATUS}` VARCHAR(50) NULL,
  `{applicant.COL_REJECT_LABEL}` VARCHAR(255) NULL,
  PRIMARY KEY (`{applicant.COL_ID}`),
  UNIQUE KEY `uq_applicants_applicant_id` (`{applicant.COL_APPLICANT_ID}`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
"""

import src.sql.constants.users_constants as user

users_table = f"""
CREATE TABLE IF NOT EXISTS `{user.TABLE_USERS}` (
  `{user.COL_ID}`         INT            NOT NULL AUTO_INCREMENT,
  `{user.COL_FIRST_NAME}` VARCHAR(100)   NOT NULL,
  `{user.COL_LAST_NAME}`  VARCHAR(100)   NOT NULL,
  `{user.COL_EMAIL}`      VARCHAR(255)   NOT NULL UNIQUE,
  `{user.COL_SALT}`       VARCHAR(32)    NOT NULL,
  `{user.COL_PASSWORD}`   VARCHAR(255)   NOT NULL,
  `{user.COL_CREATED_AT}` DATETIME(3)    NOT NULL,
  `{user.COL_CREATED_BY}` INT            NULL,
  `{user.COL_UPDATED_AT}` DATETIME(3)    NULL,
  `{user.COL_UPDATED_BY}` INT            NULL,
  `{user.COL_IS_ACTIVE}`  TINYINT(1)     NOT NULL DEFAULT 1,
  `{user.COL_TOKEN}`      VARCHAR(500)   NULL,
  `{user.COL_ROLE}`      VARCHAR(50)    NOT NULL DEFAULT 'user',
  PRIMARY KEY (`{user.COL_ID}`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
"""
