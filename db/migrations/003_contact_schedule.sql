-- 003: 지상국 교신 스케줄 (2026-12-10)
-- 안테나 1개는 한 번에 위성 1개만 추적한다. 같은 지상국에서 시간이 겹치는 교신은 하나만 예약한다.
-- 같은 통과의 중복 예약은 UNIQUE(pass_id)로 막고, "시간 겹침"은 UNIQUE로 표현할 수 없으므로
-- 예약 코드가 지상국 행을 잠근 뒤(SELECT ... FOR UPDATE) 겹침을 확인한다(app/schedule.py).
USE groundstation;

-- 위성 우선순위: 0이 가장 높다. (Planet 운영 발표의 P0/P1 아이디어를 단순화)
ALTER TABLE satellite
  ADD COLUMN IF NOT EXISTS priority TINYINT UNSIGNED NOT NULL DEFAULT 5;

-- 지상국별 안테나 전환 여유(초): 앞 교신 LOS와 다음 교신 AOS 사이에 최소 이만큼 비워 둔다.
ALTER TABLE ground_station
  ADD COLUMN IF NOT EXISTS setup_margin_s SMALLINT UNSIGNED NOT NULL DEFAULT 120;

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
