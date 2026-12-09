-- 001: 잘린 통과(partial pass) 저장 (2026-12-10)
-- 이미 만들어진 DB에 적용한다. 새로 만드는 DB는 schema.sql에 반영돼 있다.
-- Primary에만 실행하면 복제로 Replica 두 대에 전파된다.
USE groundstation;

ALTER TABLE pass
  ADD COLUMN aos_clipped BOOLEAN NOT NULL DEFAULT FALSE AFTER max_elevation_deg,
  ADD COLUMN los_clipped BOOLEAN NOT NULL DEFAULT FALSE AFTER aos_clipped,
  ADD COLUMN pass_type VARCHAR(13) AS (CASE
      WHEN aos_clipped AND los_clipped THEN 'PARTIAL_BOTH'
      WHEN aos_clipped THEN 'PARTIAL_START'
      WHEN los_clipped THEN 'PARTIAL_END'
      ELSE 'FULL' END) VIRTUAL AFTER los_clipped,
  ADD KEY ix_pass_overlap (norad_id, station_id, los_utc);
