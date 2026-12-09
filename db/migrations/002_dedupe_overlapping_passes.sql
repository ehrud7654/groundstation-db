-- 002: 시간이 겹치는 중복 통과 정리 (2026-12-10)
-- 원인: 같은 TLE라도 계산 시작 시각이 다르면 skyfield가 찾은 AOS가 1초 안팎으로 달라지고,
--       초 미만을 버리면서 UNIQUE(norad_id, station_id, aos_utc)를 피해 새 행이 생겼다.
-- 이후 적재는 시간 겹침으로 같은 통과를 찾아 병합하므로(app/ingest.py upsert_passes) 다시 생기지 않는다.
-- 같은 위성·지상국에서 겹치는 행 중 먼저 만들어진 행(pass_id가 작은 쪽)만 남긴다.
-- 적재 계정 gs_app에는 DELETE 권한이 없으므로 관리자 계정으로 Primary에서 실행한다.
USE groundstation;

SELECT COUNT(*) AS overlapping_pairs_before
FROM pass a JOIN pass b
  ON a.norad_id = b.norad_id AND a.station_id = b.station_id
 AND a.pass_id < b.pass_id AND a.aos_utc <= b.los_utc AND b.aos_utc <= a.los_utc;

DELETE b FROM pass a JOIN pass b
  ON a.norad_id = b.norad_id AND a.station_id = b.station_id
 AND a.pass_id < b.pass_id AND a.aos_utc <= b.los_utc AND b.aos_utc <= a.los_utc;

SELECT COUNT(*) AS overlapping_pairs_after
FROM pass a JOIN pass b
  ON a.norad_id = b.norad_id AND a.station_id = b.station_id
 AND a.pass_id < b.pass_id AND a.aos_utc <= b.los_utc AND b.aos_utc <= a.los_utc;
