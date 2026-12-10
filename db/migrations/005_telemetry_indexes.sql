-- 005: 텔레메트리 조회용 인덱스 (12/10, app/perf_bench.py로 전·후 측정)
-- 슬로 쿼리 로그에 걸린 두 가지 조회를 위한 것:
--   ① 통과 하나의 텔레메트리 (WHERE pass_id = ?)      → pass_id 인덱스가 없어 전체 스캔
--   ② 위성별 최근 수신 / 위성 하나의 최근 N시간    → 기본키가 (norad_id, station_id, ts_utc)라
--      지상국을 모르면 ts_utc 범위를 좁히지 못한다  → (norad_id, ts_utc)
-- 파티션 테이블 telemetry에도 같은 인덱스. 파티션 키(ts_utc)가 없는 일반 인덱스라 각 파티션에 따로 생긴다.
USE groundstation;

ALTER TABLE telemetry_plain
  ADD INDEX IF NOT EXISTS ix_telemetry_plain_pass   (pass_id, ts_utc),
  ADD INDEX IF NOT EXISTS ix_telemetry_plain_sat_ts (norad_id, ts_utc);

ALTER TABLE telemetry
  ADD INDEX IF NOT EXISTS ix_telemetry_pass   (pass_id, ts_utc),
  ADD INDEX IF NOT EXISTS ix_telemetry_sat_ts (norad_id, ts_utc);
