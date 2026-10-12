CREATE TABLE IF NOT EXISTS eventlog_meta (
  id TINYINT UNSIGNED PRIMARY KEY,
  service VARCHAR(64) NOT NULL,
  schema_version INT UNSIGNED NOT NULL
) ENGINE=InnoDB;
INSERT IGNORE INTO eventlog_meta(id,service,schema_version) VALUES(1,'engineering-events',1);
CREATE TABLE IF NOT EXISTS events (
  seq BIGINT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
  id VARCHAR(256) NOT NULL,
  run_id VARCHAR(256) NOT NULL,
  kind VARCHAR(32) NOT NULL,
  name VARCHAR(256) NOT NULL,
  at VARCHAR(40) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  received_at VARCHAR(40) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  payload LONGTEXT NOT NULL CHECK (JSON_VALID(payload)),
  UNIQUE KEY event_identity(id),
  KEY events_run(run_id,seq),
  KEY events_name(name,seq)
) ENGINE=InnoDB ROW_FORMAT=DYNAMIC DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;
