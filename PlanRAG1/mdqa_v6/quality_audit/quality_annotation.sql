-- MPlanRAG quality flags: non-destructive sidecar; canonical data remains unchanged.
CREATE DATABASE IF NOT EXISTS mdqa CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE mdqa;

CREATE TABLE IF NOT EXISTS data_quality_annotation (
  annotation_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  snapshot_sha CHAR(64) NOT NULL,
  entity_type VARCHAR(32) NOT NULL,
  entity_id VARCHAR(96) NOT NULL,
  field_path VARCHAR(128) NOT NULL,
  flag_code VARCHAR(64) NOT NULL,
  severity VARCHAR(16) NOT NULL,
  review_status VARCHAR(24) NOT NULL DEFAULT 'PENDING',
  observed_value TEXT NULL,
  reason TEXT NOT NULL,
  recommendation TEXT NOT NULL,
  evidence_file VARCHAR(255) NOT NULL,
  reviewed_at TIMESTAMP NULL DEFAULT NULL,
  reviewer VARCHAR(80) NULL,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uq_quality_flag
    (snapshot_sha, entity_type, entity_id, field_path, flag_code),
  INDEX idx_quality_review (review_status, severity),
  INDEX idx_quality_entity (entity_type, entity_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
