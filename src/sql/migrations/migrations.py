import src.sql.constants.sumsub_applicants_constants as applicant

sumsub_applicants_table = f"""
CREATE TABLE IF NOT EXISTS `{applicant.TABLE_SUMSUB_APPLICANTS}` (
  `{applicant.COL_ID}` INT NOT NULL AUTO_INCREMENT,
  `{applicant.COL_APPLICANT_ID}` CHAR(24) NOT NULL,
  `{applicant.COL_INSPECTION_ID}` CHAR(24) NULL,
  `{applicant.COL_CORRELATION_ID}` TEXT NULL,
  `{applicant.COL_EXTERNAL_USER_ID}` TEXT NOT NULL,
  `{applicant.COL_LEVEL_NAME}` TEXT NULL,
  `{applicant.COL_EVENT_TYPE}` TEXT NULL,
  `{applicant.COL_REVIEW_STATUS}` TEXT NULL,
  `{applicant.COL_REVIEW_RESULT}` TEXT NULL,
  `{applicant.COL_CREATED_AT}` DATETIME(3) NOT NULL,
  `{applicant.COL_CREATED_BY}` INT NULL,
  `{applicant.COL_UPDATED_AT}` DATETIME(3) NULL,
  `{applicant.COL_UPDATED_BY}` INT NULL,
  `{applicant.COL_IS_ACTIVE}` TINYINT(1) NOT NULL DEFAULT 1,
  `{applicant.COL_CLIENT_ID}` TEXT NULL,
  `{applicant.COL_SANDBOX_MODE}` TINYINT(1) NOT NULL DEFAULT 0,
  `{applicant.COL_PHONE_VERIFICATION_STATUS}` TEXT NULL,
  `{applicant.COL_QUESTIONNAIRE_STATUS}` TEXT NULL,
  `{applicant.COL_IDENTITY_VERIFICATION_STATUS}` TEXT NULL,
  `{applicant.COL_PROOF_OF_RESIDENCE_STATUS}` TEXT NULL,
  `{applicant.COL_REJECT_LABEL}` TEXT NULL,
  PRIMARY KEY (`{applicant.COL_ID}`),
  UNIQUE KEY `uq_applicants_applicant_id` (`{applicant.COL_APPLICANT_ID}`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
"""

import src.sql.constants.users_constants as user

users_table = f"""
CREATE TABLE IF NOT EXISTS `{user.TABLE_USERS}` (
  `{user.COL_ID}` INT NOT NULL AUTO_INCREMENT,
  `{user.COL_FIRST_NAME}` TEXT NOT NULL,
  `{user.COL_LAST_NAME}` TEXT NOT NULL,
  `{user.COL_EMAIL}` VARCHAR(100) NOT NULL UNIQUE,
  `{user.COL_SALT}` VARCHAR(32) NOT NULL,
  `{user.COL_PASSWORD}` TEXT NOT NULL,
  `{user.COL_CREATED_AT}` DATETIME(3) NOT NULL,
  `{user.COL_CREATED_BY}` INT NULL,
  `{user.COL_UPDATED_AT}` DATETIME(3) NULL,
  `{user.COL_UPDATED_BY}` INT NULL,
  `{user.COL_IS_ACTIVE}` TINYINT(1) NOT NULL DEFAULT 1,
  `{user.COL_TOKEN}` TEXT NULL,
  `{user.COL_ROLE}` VARCHAR(20) NOT NULL DEFAULT 'user',
  PRIMARY KEY (`{user.COL_ID}`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
"""

import src.sql.constants.sumsub_questionnaire_constants as questionnaire

questionnaire_table = f"""
CREATE TABLE IF NOT EXISTS `{questionnaire.TABLE_QUESTIONNAIRE}` (
  `{questionnaire.COL_ID}` INT NOT NULL AUTO_INCREMENT,
  `{questionnaire.COL_APPLICANT_ID}` CHAR(24) NOT NULL,
  `{questionnaire.COL_RESIDENTIAL_ADDRESS}` TEXT NULL,
  `{questionnaire.COL_PEP_STATUS}` VARCHAR(20) NULL,
  `{questionnaire.COL_EMPLOYMENT_STATUS}` TEXT NULL,
  `{questionnaire.COL_INDUSTRY}` TEXT NULL,
  `{questionnaire.COL_GROSS_ANNUAL_INCOME}` TEXT NULL,
  `{questionnaire.COL_NET_ASSET_VALUE}` TEXT NULL,
  `{questionnaire.COL_EXPECTED_INVESTMENT}` TEXT NULL,
  `{questionnaire.COL_SOURCE_OF_WEALTH}` TEXT NULL,
  `{questionnaire.COL_PROOF_SOW_URL}` TEXT NULL,
  `{questionnaire.COL_FX_KNOWLEDGE}` TEXT NULL,
  `{questionnaire.COL_NET_ASSETS_OVER_1_1M}` TEXT NULL,
  `{questionnaire.COL_ACCREDITED}` TEXT NULL,
  `{questionnaire.COL_EMPLOYEE_OF_LICENSED_BODY}` TEXT NULL,
  `{questionnaire.COL_CLASSIFIED_PROFESSIONAL}` TINYINT(1) NULL,
  `{questionnaire.COL_CLASSIFIED_ORDINARY}` TINYINT(1) NULL,
  `{questionnaire.COL_FX_CFD_KNOWLEDGE_LEVEL}` TEXT NULL,
  `{questionnaire.COL_CFD_TRADE_FREQUENCY}` TEXT NULL,
  `{questionnaire.COL_OCCUPATION_FINANCE_BACKGROUND}` TEXT NULL,
  `{questionnaire.COL_CFD_APPROPRIATE}` TINYINT(1) NULL,
  `{questionnaire.COL_CFD_INAPPROPRIATE}` TINYINT(1) NULL,
  `{questionnaire.COL_US_TAXPAYER}` TEXT NULL,
  `{questionnaire.COL_US_TIN}` TEXT NULL,
  `{questionnaire.COL_OTHER_COUNTRY_TAX}` TEXT NULL,
  `{questionnaire.COL_COUNTRY_OF_TAX_RESIDENCY}` TEXT NULL,
  `{questionnaire.COL_OTHER_COUNTRY_TAX_NUMBER}` TEXT NULL,
  `{questionnaire.COL_ACCOUNT_CURRENCY}` TEXT NULL,
  `{questionnaire.COL_CLIENT_DECLARATION_AGREE}` TINYINT(1) NULL,
  `{questionnaire.COL_CREATED_AT}` DATETIME(3) NOT NULL,
  `{questionnaire.COL_CREATED_BY}` INT NULL,
  `{questionnaire.COL_UPDATED_AT}` DATETIME(3) NULL,
  `{questionnaire.COL_UPDATED_BY}` INT NULL,
  `{questionnaire.COL_IS_ACTIVE}` TINYINT(1) NOT NULL DEFAULT 1,
  PRIMARY KEY (`{questionnaire.COL_ID}`),
  UNIQUE KEY `uq_questionnaire_applicant_id` (`{questionnaire.COL_APPLICANT_ID}`),
  CONSTRAINT `fk_questionnaire_applicant_id`
    FOREIGN KEY (`{questionnaire.COL_APPLICANT_ID}`)
    REFERENCES `{applicant.TABLE_SUMSUB_APPLICANTS}`(`{applicant.COL_APPLICANT_ID}`)
    ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
"""

alter_questionnaire_table_add_crm_sync = f"""
ALTER TABLE {questionnaire.TABLE_QUESTIONNAIRE}
ADD COLUMN {questionnaire.COL_CRM_SYNC}
  TINYINT(1) NOT NULL DEFAULT 0;
"""

import src.sql.constants.sumsub_applicants_constants as applicant
import src.sql.constants.sumsub_applicants_sow_document_constants as sumsub_applicants_sow_document

sumsub_applicants_sow_document_table = f"""
CREATE TABLE IF NOT EXISTS `{sumsub_applicants_sow_document.TABLE_SUMSUB_APPLICANTS_SOW_DOCUMENT}` (
  `{sumsub_applicants_sow_document.COL_ID}` INT NOT NULL AUTO_INCREMENT,
  `{sumsub_applicants_sow_document.COL_APPLICANT_ID}` CHAR(24) NOT NULL,
  `{sumsub_applicants_sow_document.COL_DOC_NAME}` TEXT NULL,
  `{sumsub_applicants_sow_document.COL_DOC_ID}` CHAR(24) NULL,
  `{sumsub_applicants_sow_document.COL_PATH}` TEXT NULL,
  `{sumsub_applicants_sow_document.COL_CREATED_AT}` DATETIME(3) NOT NULL,
  `{sumsub_applicants_sow_document.COL_CREATED_BY}` INT NULL,
  `{sumsub_applicants_sow_document.COL_UPDATED_AT}` DATETIME(3) NULL,
  `{sumsub_applicants_sow_document.COL_UPDATED_BY}` INT NULL,
  `{sumsub_applicants_sow_document.COL_IS_ACTIVE}` TINYINT(1) NOT NULL DEFAULT 1,
  `{sumsub_applicants_sow_document.COL_CRM_SYNC}` TINYINT(1) NOT NULL DEFAULT 0,
  PRIMARY KEY (`{sumsub_applicants_sow_document.COL_ID}`),
  KEY `idx_applicant_images_applicant_id` (`{sumsub_applicants_sow_document.COL_APPLICANT_ID}`),
  CONSTRAINT `fk_applicant_images_applicant_id`
    FOREIGN KEY (`{sumsub_applicants_sow_document.COL_APPLICANT_ID}`)
    REFERENCES `{applicant.TABLE_SUMSUB_APPLICANTS}`(`{applicant.COL_APPLICANT_ID}`)
    ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
"""

import src.sql.constants.sow_level_sumsub_applicants_constants as sow_level_sumsub_applicants

sow_level_applicants_table = f"""
CREATE TABLE IF NOT EXISTS `{sow_level_sumsub_applicants.TABLE_SOW_LEVEL_APPLICANTS}` (
  `{sow_level_sumsub_applicants.COL_ID}` INT NOT NULL AUTO_INCREMENT,
  `{sow_level_sumsub_applicants.COL_DAMAN_2025_APPLICANT_ID}` CHAR(24) NOT NULL,
  `{sow_level_sumsub_applicants.COL_IS_ONGOING}` TINYINT(1) NOT NULL DEFAULT 0,
  `{sow_level_sumsub_applicants.COL_CREATED_AT}` DATETIME(3) NOT NULL,
  `{sow_level_sumsub_applicants.COL_CREATED_BY}` INT NULL,
  `{sow_level_sumsub_applicants.COL_UPDATED_AT}` DATETIME(3) NULL,
  `{sow_level_sumsub_applicants.COL_UPDATED_BY}` INT NULL,
  `{sow_level_sumsub_applicants.COL_IS_ACTIVE}` TINYINT(1) NOT NULL DEFAULT 1,
  PRIMARY KEY (`{sow_level_sumsub_applicants.COL_ID}`),
  UNIQUE KEY `uq_sow_level_applicants_applicant_id` (`{sow_level_sumsub_applicants.COL_DAMAN_2025_APPLICANT_ID}`),
  CONSTRAINT `fk_sow_level_applicant`
    FOREIGN KEY (`{sow_level_sumsub_applicants.COL_DAMAN_2025_APPLICANT_ID}`)
    REFERENCES `{applicant.TABLE_SUMSUB_APPLICANTS}` (`{applicant.COL_APPLICANT_ID}`)
    ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
"""
import src.sql.constants.sumsub_applicants_constants as applicant
import src.sql.constants.sumsub_applicants_sow_level_document_constants as sow_level_doc

sumsub_applicants_sow_level_document_table = f"""
CREATE TABLE IF NOT EXISTS `{sow_level_doc.TABLE_SUMSUB_APPLICANTS_SOW_LEVEL_DOCUMENT}` (
  `{sow_level_doc.COL_ID}` INT NOT NULL AUTO_INCREMENT,
  `{sow_level_doc.COL_APPLICANT_ID}` CHAR(24) NOT NULL,
  `{sow_level_doc.COL_DOC_NAME}` TEXT NULL,
  `{sow_level_doc.COL_DOC_ID}` CHAR(24) NULL,
  `{sow_level_doc.COL_PATH}` TEXT NULL,
  `{sow_level_doc.COL_CREATED_AT}` DATETIME(3) NOT NULL,
  `{sow_level_doc.COL_CREATED_BY}` INT NULL,
  `{sow_level_doc.COL_UPDATED_AT}` DATETIME(3) NULL,
  `{sow_level_doc.COL_UPDATED_BY}` INT NULL,
  `{sow_level_doc.COL_IS_ACTIVE}` TINYINT(1) NOT NULL DEFAULT 1,
  `{sow_level_doc.COL_CRM_SYNC}` TINYINT(1) NOT NULL DEFAULT 0,
  PRIMARY KEY (`{sow_level_doc.COL_ID}`),
  KEY `idx_sow_level_images_applicant_id` (`{sow_level_doc.COL_APPLICANT_ID}`),
  CONSTRAINT `fk_sow_level_images_applicant_id`
    FOREIGN KEY (`{sow_level_doc.COL_APPLICANT_ID}`)
    REFERENCES `{applicant.TABLE_SUMSUB_APPLICANTS}`(`{applicant.COL_APPLICANT_ID}`)
    ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
"""

import src.sql.constants.sumsub_sow_level_questionnaire_constants as sow_level_q
import src.sql.constants.sumsub_applicants_constants as applicant

sumsub_sow_level_questionnaire_table = f"""
CREATE TABLE IF NOT EXISTS `{sow_level_q.TABLE_SUMSUB_SOW_LEVEL_QUESTIONNAIRE}` (
  `{sow_level_q.COL_ID}` INT NOT NULL AUTO_INCREMENT,
  `{sow_level_q.COL_APPLICANT_ID}` CHAR(24) NOT NULL,

  /* Section A */
  `{sow_level_q.COL_SOURCE_OF_FUNDS}` TEXT NULL,

  /* Section B */
  `{sow_level_q.COL_SOW_DETAILS}` TEXT NULL,
  `{sow_level_q.COL_SECTIONB_PREFERRED_CURRENCY}` VARCHAR(16) NULL,
  `{sow_level_q.COL_TOTAL_NET_WORTH_USD}` TEXT NULL,

  /* Breakdown of wealth */
  `{sow_level_q.COL_BREAKDOWN_EMPLOYMENT_EARNINGS}` TEXT NULL,
  `{sow_level_q.COL_BREAKDOWN_PREFERRED_CURRENCY}` VARCHAR(16) NULL,
  `{sow_level_q.COL_BREAKDOWN_EMPLOYMENT_EARN_T7LI2}` TEXT NULL,
  `{sow_level_q.COL_BREAKDOWN_INVESTMENT_PORTFOLIO}` TEXT NULL,
  `{sow_level_q.COL_BREAKDOWN_BUSINESS_VENTURES}` TEXT NULL,
  `{sow_level_q.COL_BREAKDOWN_REAL_ESTATE_HOLDINGS}` TEXT NULL,
  `{sow_level_q.COL_BREAKDOWN_OTHER}` TEXT NULL,

  /* Source of wealth doc */
  `{sow_level_q.COL_OCCUPATION_PROFESSION}` TEXT NULL,
  `{sow_level_q.COL_SALARY_PER_ANNUM}` TEXT NULL,
  `{sow_level_q.COL_EMPLOYER_NAME}` TEXT NULL,
  `{sow_level_q.COL_ATTACHED_DOCUMENT}` TEXT NULL,

  /* Section C */
  `{sow_level_q.COL_DECLARATION}` TINYINT(1) NULL,

  /* Audit */
  `{sow_level_q.COL_CREATED_AT}` DATETIME(3) NOT NULL,
  `{sow_level_q.COL_CREATED_BY}` INT NULL,
  `{sow_level_q.COL_UPDATED_AT}` DATETIME(3) NULL,
  `{sow_level_q.COL_UPDATED_BY}` INT NULL,
  `{sow_level_q.COL_IS_ACTIVE}` TINYINT(1) NOT NULL DEFAULT 1,
  `{sow_level_q.COL_CRM_SYNC}` TINYINT(1) NOT NULL DEFAULT 0,

  PRIMARY KEY (`{sow_level_q.COL_ID}`),
  UNIQUE KEY `uq_sow_level_questionnaire_applicant_id` (`{sow_level_q.COL_APPLICANT_ID}`),
  CONSTRAINT `fk_sow_level_questionnaire_applicant_id`
    FOREIGN KEY (`{sow_level_q.COL_APPLICANT_ID}`)
    REFERENCES `{applicant.TABLE_SUMSUB_APPLICANTS}`(`{applicant.COL_APPLICANT_ID}`)
    ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
"""

alter_questionnaire_table_add_place_of_birth = f"""
ALTER TABLE `{questionnaire.TABLE_QUESTIONNAIRE}`
ADD COLUMN `{questionnaire.COL_PLACE_OF_BIRTH}` VARCHAR(255) NULL DEFAULT 'N/A';
"""

alter_sumsub_applicants_selfie_status = f"""
ALTER TABLE `{applicant.TABLE_SUMSUB_APPLICANTS}`
ADD COLUMN `{applicant.COL_SELFIE_STATUS}` TEXT NULL;
"""

alter_sumsub_applicants_table_is_in_reset = f"""
ALTER TABLE {applicant.TABLE_SUMSUB_APPLICANTS}
ADD COLUMN {applicant.COL_IS_IN_RESET}
  TINYINT(1) NOT NULL DEFAULT 0;
"""

alter_questionnaire_drop_fk_and_unique = f"""
ALTER TABLE `{questionnaire.TABLE_QUESTIONNAIRE}`
DROP FOREIGN KEY `fk_questionnaire_applicant_id`,
DROP INDEX `uq_questionnaire_applicant_id`;
"""
alter_questionnaire_add_non_unique_fk = f"""
ALTER TABLE `{questionnaire.TABLE_QUESTIONNAIRE}`
ADD INDEX `idx_questionnaire_applicant_id` (`{questionnaire.COL_APPLICANT_ID}`),
ADD CONSTRAINT `fk_questionnaire_applicant_id`
  FOREIGN KEY (`{questionnaire.COL_APPLICANT_ID}`)
  REFERENCES `{applicant.TABLE_SUMSUB_APPLICANTS}`(`{applicant.COL_APPLICANT_ID}`)
  ON DELETE CASCADE;
"""
alter_questionnaire_add_nationality_fields = f"""
ALTER TABLE `{questionnaire.TABLE_QUESTIONNAIRE}`
ADD COLUMN `{questionnaire.COL_HOLD_OTHER_NATIONALITIES}` VARCHAR(20) NULL,
ADD COLUMN `{questionnaire.COL_OTHER_NATIONALITY}` VARCHAR(255) NULL,
ADD COLUMN `{questionnaire.COL_HOLD_ADDITIONAL_NATIONALITIES}` VARCHAR(20) NULL,
ADD COLUMN `{questionnaire.COL_ADDITIONAL_NATIONALITY}` VARCHAR(255) NULL;
"""

alter_questionnaire_add_tax_fields = f"""
ALTER TABLE `{questionnaire.TABLE_QUESTIONNAIRE}`
ADD COLUMN `{questionnaire.COL_COUNTRY_OF_TAX_RESIDENCY_PRIMARY}` VARCHAR(255) NULL,
ADD COLUMN `{questionnaire.COL_HAS_TIN}` VARCHAR(20) NULL,
ADD COLUMN `{questionnaire.COL_NO_TIN_REASON}` TEXT NULL,
ADD COLUMN `{questionnaire.COL_NO_TIN_EXPLANATION}` TEXT NULL,
ADD COLUMN `{questionnaire.COL_HAS_OTHER_TAX_COUNTRY}` VARCHAR(20) NULL,
ADD COLUMN `{questionnaire.COL_HAS_TIN_OTHER_COUNTRY}` VARCHAR(20) NULL,
ADD COLUMN `{questionnaire.COL_OTHER_COUNTRY_TIN}` TEXT NULL,
ADD COLUMN `{questionnaire.COL_NO_TIN_OTHER_REASON}` TEXT NULL,
ADD COLUMN `{questionnaire.COL_NO_TIN_OTHER_EXPLANATION}` TEXT NULL,
ADD COLUMN `{questionnaire.COL_TAX_RESIDENCY_DECLARATION_AGREE}` TINYINT(1) NULL;
"""

alter_questionnaire_add_fatca_fields = f"""
ALTER TABLE `{questionnaire.TABLE_QUESTIONNAIRE}`
ADD COLUMN `{questionnaire.COL_HOLDS_TAX_RESIDENCY}` VARCHAR(20) NULL,
ADD COLUMN `{questionnaire.COL_US_TIN_FATCA}` VARCHAR(255) NULL;
"""
alter_questionnaire_add_tax_statement_field = f"""
ALTER TABLE `{questionnaire.TABLE_QUESTIONNAIRE}`
ADD COLUMN `{questionnaire.COL_TAX_STATEMENT_URL}` TEXT NULL;
"""

import src.sql.constants.sumsub_applicants_document_constants as applicant_document

sumsub_applicants_document_table = f"""
CREATE TABLE IF NOT EXISTS `{applicant_document.TABLE_SUMSUB_APPLICANTS_DOCUMENT}` (
  `{applicant_document.COL_ID}` INT NOT NULL AUTO_INCREMENT,
  `{applicant_document.COL_APPLICANT_ID}` CHAR(24) NOT NULL,
  `{applicant_document.COL_DOC_TYPE}` VARCHAR(64) NULL,
  `{applicant_document.COL_DOC_SUBTYPE}` VARCHAR(64) NULL,
  `{applicant_document.COL_SUMSUB_RESOURCE_ID}` VARCHAR(64) NOT NULL,
  `{applicant_document.COL_DOC_NAME}` TEXT NULL,
  `{applicant_document.COL_REVIEW_ANSWER}` VARCHAR(16) NULL,
  `{applicant_document.COL_PATH}` TEXT NULL,
  `{applicant_document.COL_CREATED_AT}` DATETIME(3) NOT NULL,
  `{applicant_document.COL_CREATED_BY}` INT NULL,
  `{applicant_document.COL_UPDATED_AT}` DATETIME(3) NULL,
  `{applicant_document.COL_UPDATED_BY}` INT NULL,
  `{applicant_document.COL_IS_ACTIVE}` TINYINT(1) NOT NULL DEFAULT 1,
  `{applicant_document.COL_CRM_SYNC}` TINYINT(1) NOT NULL DEFAULT 0,
  PRIMARY KEY (`{applicant_document.COL_ID}`),
  UNIQUE KEY `uq_applicant_document_resource`
    (`{applicant_document.COL_APPLICANT_ID}`, `{applicant_document.COL_SUMSUB_RESOURCE_ID}`),
  KEY `idx_applicant_document_applicant_id` (`{applicant_document.COL_APPLICANT_ID}`),
  CONSTRAINT `fk_applicant_document_applicant_id`
    FOREIGN KEY (`{applicant_document.COL_APPLICANT_ID}`)
    REFERENCES `{applicant.TABLE_SUMSUB_APPLICANTS}`(`{applicant.COL_APPLICANT_ID}`)
    ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
"""

import src.sql.constants.sumsub_applicants_tax_statement_document_constants as sumsub_applicants_tax_statement_document

sumsub_applicants_tax_statement_document_table = f"""
CREATE TABLE IF NOT EXISTS `{sumsub_applicants_tax_statement_document.TABLE_SUMSUB_APPLICANTS_TAX_STATEMENT_DOCUMENT}` (
  `{sumsub_applicants_tax_statement_document.COL_ID}` INT NOT NULL AUTO_INCREMENT,
  `{sumsub_applicants_tax_statement_document.COL_APPLICANT_ID}` CHAR(24) NOT NULL,
  `{sumsub_applicants_tax_statement_document.COL_DOC_NAME}` TEXT NULL,
  `{sumsub_applicants_tax_statement_document.COL_DOC_ID}` CHAR(24) NULL,
  `{sumsub_applicants_tax_statement_document.COL_SOURCE_IMAGE_ID}` VARCHAR(255) NULL,
  `{sumsub_applicants_tax_statement_document.COL_PATH}` TEXT NULL,
  `{sumsub_applicants_tax_statement_document.COL_CREATED_AT}` DATETIME(3) NOT NULL,
  `{sumsub_applicants_tax_statement_document.COL_CREATED_BY}` INT NULL,
  `{sumsub_applicants_tax_statement_document.COL_UPDATED_AT}` DATETIME(3) NULL,
  `{sumsub_applicants_tax_statement_document.COL_UPDATED_BY}` INT NULL,
  `{sumsub_applicants_tax_statement_document.COL_IS_ACTIVE}` TINYINT(1) NOT NULL DEFAULT 1,
  `{sumsub_applicants_tax_statement_document.COL_CRM_SYNC}` TINYINT(1) NOT NULL DEFAULT 0,
  PRIMARY KEY (`{sumsub_applicants_tax_statement_document.COL_ID}`),
  KEY `idx_tax_statement_applicant_id` (`{sumsub_applicants_tax_statement_document.COL_APPLICANT_ID}`),
  CONSTRAINT `fk_tax_statement_applicant_id`
    FOREIGN KEY (`{sumsub_applicants_tax_statement_document.COL_APPLICANT_ID}`)
    REFERENCES `{applicant.TABLE_SUMSUB_APPLICANTS}`(`{applicant.COL_APPLICANT_ID}`)
    ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
"""


import src.sql.constants.sumsub_seychelles_log_constants as sey_log

sumsub_seychelles_sumsub_request_log_table = f"""
CREATE TABLE IF NOT EXISTS `{sey_log.TABLE_SEYCHELLES_SUMSUB_REQUEST_LOG}` (
  `{sey_log.COL_ID}` BIGINT NOT NULL AUTO_INCREMENT,
  `{sey_log.COL_APPLICANT_ID}` VARCHAR(64) NULL,
  `{sey_log.COL_PAYLOAD}` JSON NOT NULL,
  `{sey_log.COL_CREATED_AT}` DATETIME(3) NOT NULL,
  PRIMARY KEY (`{sey_log.COL_ID}`),
  KEY `idx_sey_sumsub_log_applicant` (`{sey_log.COL_APPLICANT_ID}`),
  KEY `idx_sey_sumsub_log_created_at` (`{sey_log.COL_CREATED_AT}`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
"""

sumsub_seychelles_request_log_table = f"""
CREATE TABLE IF NOT EXISTS `{sey_log.TABLE_SEYCHELLES_REQUEST_LOG}` (
  `{sey_log.COL_ID}` BIGINT NOT NULL AUTO_INCREMENT,
  `{sey_log.COL_APPLICANT_ID}` VARCHAR(64) NULL,
  `{sey_log.COL_DESTINATION}` VARCHAR(32) NOT NULL,
  `{sey_log.COL_PURPOSE}` VARCHAR(255) NOT NULL,
  `{sey_log.COL_ACTION}` VARCHAR(64) NOT NULL,
  `{sey_log.COL_METHOD}` VARCHAR(8) NOT NULL,
  `{sey_log.COL_URL}` TEXT NOT NULL,
  `{sey_log.COL_REQUEST_BODY}` JSON NULL,
  `{sey_log.COL_RESPONSE_STATUS}` INT NULL,
  `{sey_log.COL_RESPONSE_BODY}` MEDIUMTEXT NULL,
  `{sey_log.COL_CREATED_AT}` DATETIME(3) NOT NULL,
  PRIMARY KEY (`{sey_log.COL_ID}`),
  KEY `idx_sey_request_log_applicant` (`{sey_log.COL_APPLICANT_ID}`),
  KEY `idx_sey_request_log_created_at` (`{sey_log.COL_CREATED_AT}`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
"""