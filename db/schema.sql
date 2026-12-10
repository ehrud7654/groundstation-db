-- 위성 지상국 운영 DB 스키마 (MariaDB 11.4)
-- 이 파일은 Primary에만 적용한다. Replica에는 복제로 전달된다.

CREATE DATABASE IF NOT EXISTS groundstation
  CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE groundstation;

-- 지상국 사이트. 프로젝트용 가상 사이트이며 실제 기관 시설이 아니다.
CREATE TABLE IF NOT EXISTS ground_station (
  station_id        SMALLINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  code              CHAR(3)       NOT NULL,
  name              VARCHAR(100)  NOT NULL,
  latitude_deg      DECIMAL(9,6)  NOT NULL,
  longitude_deg     DECIMAL(9,6)  NOT NULL,
  altitude_m        DECIMAL(7,1)  NOT NULL DEFAULT 0,
  min_elevation_deg DECIMAL(4,1)  NOT NULL DEFAULT 10.0,
  setup_margin_s    SMALLINT UNSIGNED NOT NULL DEFAULT 120,  -- 안테나 전환 여유(초)
  created_at        DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uq_station_code (code),
  CONSTRAINT ck_station_lat CHECK (latitude_deg BETWEEN -90 AND 90),
  CONSTRAINT ck_station_lon CHECK (longitude_deg BETWEEN -180 AND 180)
) ENGINE=InnoDB;

-- 위성. NORAD 카탈로그 번호가 자연키다.
CREATE TABLE IF NOT EXISTS satellite (
  norad_id    INT UNSIGNED PRIMARY KEY,
  name        VARCHAR(100) NOT NULL,
  priority    TINYINT UNSIGNED NOT NULL DEFAULT 5,  -- 0이 가장 높음
  created_at  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

-- 궤도 요소(TLE). 같은 위성의 같은 epoch는 한 번만 저장한다.
CREATE TABLE IF NOT EXISTS tle (
  tle_id      BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  norad_id    INT UNSIGNED NOT NULL,
  epoch_utc   DATETIME(6)  NOT NULL,
  line1       CHAR(69)     NOT NULL,
  line2       CHAR(69)     NOT NULL,
  fetched_at  DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uq_tle_sat_epoch (norad_id, epoch_utc),
  CONSTRAINT fk_tle_satellite FOREIGN KEY (norad_id) REFERENCES satellite (norad_id)
) ENGINE=InnoDB;

-- 지상국 위로 위성이 지나가는 시간(통과). 어떤 TLE로 계산했는지 남긴다.
-- AOS: 신호 획득(최저 앙각 위로 올라옴), TCA: 최대 앙각, LOS: 신호 손실.
-- aos_clipped/los_clipped: 계산 구간 경계에 걸려 잘린 통과(partial pass). 잘린 쪽 시각은 구간 경계다.
CREATE TABLE IF NOT EXISTS pass (
  pass_id            BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  norad_id           INT UNSIGNED      NOT NULL,
  station_id         SMALLINT UNSIGNED NOT NULL,
  tle_id             BIGINT UNSIGNED   NOT NULL,
  aos_utc            DATETIME          NOT NULL,
  tca_utc            DATETIME          NOT NULL,
  los_utc            DATETIME          NOT NULL,
  max_elevation_deg  DECIMAL(4,1)      NOT NULL,
  aos_clipped        BOOLEAN           NOT NULL DEFAULT FALSE,
  los_clipped        BOOLEAN           NOT NULL DEFAULT FALSE,
  pass_type          VARCHAR(13) AS (CASE
                       WHEN aos_clipped AND los_clipped THEN 'PARTIAL_BOTH'
                       WHEN aos_clipped THEN 'PARTIAL_START'
                       WHEN los_clipped THEN 'PARTIAL_END'
                       ELSE 'FULL' END) VIRTUAL,
  created_at         DATETIME          NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uq_pass (norad_id, station_id, aos_utc),
  KEY ix_pass_station_time (station_id, aos_utc),
  KEY ix_pass_overlap (norad_id, station_id, los_utc),
  CONSTRAINT fk_pass_satellite FOREIGN KEY (norad_id)   REFERENCES satellite (norad_id),
  CONSTRAINT fk_pass_station   FOREIGN KEY (station_id) REFERENCES ground_station (station_id),
  CONSTRAINT fk_pass_tle       FOREIGN KEY (tle_id)     REFERENCES tle (tle_id),
  CONSTRAINT ck_pass_order CHECK (aos_utc <= tca_utc AND tca_utc <= los_utc)
) ENGINE=InnoDB;

-- 교신 스케줄: 같은 지상국에서 시간이 겹치는 예약은 app/schedule.py가 지상국 행 잠금으로 막는다.
CREATE TABLE IF NOT EXISTS contact_schedule (
  schedule_id  BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  pass_id      BIGINT UNSIGNED   NOT NULL,
  station_id   SMALLINT UNSIGNED NOT NULL,
  norad_id     INT UNSIGNED      NOT NULL,
  start_utc    DATETIME          NOT NULL,
  end_utc      DATETIME          NOT NULL,
  priority     TINYINT UNSIGNED  NOT NULL,
  status       ENUM('PLANNED','DONE','FAILED','CANCELLED') NOT NULL DEFAULT 'PLANNED',
  booked_by    VARCHAR(30)       NOT NULL,
  created_at   DATETIME          NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uq_schedule_pass (pass_id),
  KEY ix_schedule_station_time (station_id, start_utc, end_utc),
  CONSTRAINT fk_schedule_pass    FOREIGN KEY (pass_id)    REFERENCES pass (pass_id),
  CONSTRAINT fk_schedule_station FOREIGN KEY (station_id) REFERENCES ground_station (station_id),
  CONSTRAINT ck_schedule_order CHECK (start_utc < end_utc)
) ENGINE=InnoDB;

-- 텔레메트리: telemetry는 일 단위 파티션(보존 기간 지난 날은 DROP PARTITION), telemetry_plain은 비교 실험용.
-- 파티션 테이블은 외래키를 가질 수 없어 FK를 두지 않는다. 자세한 이유는 db/migrations/004_telemetry.sql.
CREATE TABLE IF NOT EXISTS telemetry (
  norad_id    INT UNSIGNED      NOT NULL,
  station_id  SMALLINT UNSIGNED NOT NULL,
  ts_utc      DATETIME          NOT NULL,
  pass_id     BIGINT UNSIGNED   NOT NULL,
  voltage_v   DECIMAL(5,2)      NOT NULL,
  temp_c      DECIMAL(5,1)      NOT NULL,
  rssi_dbm    DECIMAL(5,1)      NOT NULL,
  PRIMARY KEY (norad_id, station_id, ts_utc),
  KEY ix_telemetry_ts (ts_utc),
  KEY ix_telemetry_pass (pass_id, ts_utc),        -- 005: 통과 하나의 텔레메트리
  KEY ix_telemetry_sat_ts (norad_id, ts_utc)     -- 005: 위성별 최근 수신
) ENGINE=InnoDB
PARTITION BY RANGE (TO_DAYS(ts_utc)) (
  PARTITION p20261208 VALUES LESS THAN (TO_DAYS('2026-12-09')),
  PARTITION p20261209 VALUES LESS THAN (TO_DAYS('2026-12-10')),
  PARTITION p20261210 VALUES LESS THAN (TO_DAYS('2026-12-11')),
  PARTITION p20261211 VALUES LESS THAN (TO_DAYS('2026-12-12')),
  PARTITION p20261212 VALUES LESS THAN (TO_DAYS('2026-12-13')),
  PARTITION pmax      VALUES LESS THAN MAXVALUE
);

CREATE TABLE IF NOT EXISTS telemetry_plain (
  norad_id    INT UNSIGNED      NOT NULL,
  station_id  SMALLINT UNSIGNED NOT NULL,
  ts_utc      DATETIME          NOT NULL,
  pass_id     BIGINT UNSIGNED   NOT NULL,
  voltage_v   DECIMAL(5,2)      NOT NULL,
  temp_c      DECIMAL(5,1)      NOT NULL,
  rssi_dbm    DECIMAL(5,1)      NOT NULL,
  PRIMARY KEY (norad_id, station_id, ts_utc),
  KEY ix_telemetry_plain_ts (ts_utc),
  KEY ix_telemetry_plain_pass (pass_id, ts_utc),
  KEY ix_telemetry_plain_sat_ts (norad_id, ts_utc)
) ENGINE=InnoDB;

-- 가상 지상국 3곳 (도시 좌표만 사용)
INSERT INTO ground_station (code, name, latitude_deg, longitude_deg, altitude_m, min_elevation_deg) VALUES
  ('DJN', 'Virtual Site Daejeon', 36.350400, 127.384500, 60.0, 10.0),
  ('SEL', 'Virtual Site Seoul',   37.566500, 126.978000, 40.0, 10.0),
  ('JEJ', 'Virtual Site Jeju',    33.499600, 126.531200, 20.0, 10.0)
ON DUPLICATE KEY UPDATE name = VALUES(name);

-- 애플리케이션 계정: 적재 스크립트가 쓰는 최소 권한 계정
CREATE USER IF NOT EXISTS 'gs_app'@'%' IDENTIFIED BY 'gs_app_pw';
GRANT SELECT, INSERT, UPDATE ON groundstation.* TO 'gs_app'@'%';
