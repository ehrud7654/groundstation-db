-- 004: 텔레메트리 저장 (2026-12-10)
-- 교신 중 1초마다 들어오는 위성 상태값(전압·온도·수신 세기). 시간이 지나면 오래된 날짜부터 지운다.
--
-- telemetry       : 일 단위 RANGE 파티션. 보존 기간이 지난 날은 DROP PARTITION으로 지운다.
-- telemetry_plain : 같은 구조의 파티션 없는 테이블. DELETE와 비교 실험용 (app/retention_bench.py).
--
-- 제약 (MariaDB):
--  - 파티션 테이블은 외래키를 가질 수 없다 → pass/satellite FK를 두지 않는다. 비교를 공정하게 하려고 plain도 같게 둔다.
--  - 모든 UNIQUE/PRIMARY KEY에 파티션 컬럼(ts_utc)이 들어가야 한다.
-- 파티션 범위는 app/telemetry_gen.py --reset 이 실제 데이터 날짜에 맞춰 다시 짠다.
USE groundstation;

CREATE TABLE IF NOT EXISTS telemetry (
  norad_id    INT UNSIGNED      NOT NULL,
  station_id  SMALLINT UNSIGNED NOT NULL,
  ts_utc      DATETIME          NOT NULL,
  pass_id     BIGINT UNSIGNED   NOT NULL,
  voltage_v   DECIMAL(5,2)      NOT NULL,
  temp_c      DECIMAL(5,1)      NOT NULL,
  rssi_dbm    DECIMAL(5,1)      NOT NULL,
  PRIMARY KEY (norad_id, station_id, ts_utc),
  KEY ix_telemetry_ts (ts_utc)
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
  KEY ix_telemetry_plain_ts (ts_utc)
) ENGINE=InnoDB;
