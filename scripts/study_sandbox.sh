#!/usr/bin/env bash
# SQL 기초 연습용 DB(study)를 만든다. 프로젝트 DB(groundstation)의 일부를 복사해서 쓰므로
# 연습 중에 INSERT·UPDATE·DELETE를 마음껏 해도 프로젝트 데이터는 그대로다.
# 언제든 다시 실행하면 처음 상태로 돌아간다.
#   - study.satellite, study.ground_station : 원본 그대로 복사
#   - study.pass                            : 2026-12-10 하루치 통과만 복사
#   - study.memo                            : 빈 연습용 테이블 (INSERT 연습)
# Primary에 만들기 때문에 Replica 두 대에도 복제된다(복제가 어떻게 따라오는지 보는 것도 연습).
set -euo pipefail
export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"
docker exec -i gs-primary mariadb -uroot -prootpw <<'SQL'
DROP DATABASE IF EXISTS study;
CREATE DATABASE study CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE study;

CREATE TABLE ground_station LIKE groundstation.ground_station;
INSERT INTO ground_station SELECT * FROM groundstation.ground_station;

CREATE TABLE satellite LIKE groundstation.satellite;
INSERT INTO satellite SELECT * FROM groundstation.satellite;

CREATE TABLE pass (
  pass_id           BIGINT UNSIGNED PRIMARY KEY,
  norad_id          INT UNSIGNED      NOT NULL,
  station_id        SMALLINT UNSIGNED NOT NULL,
  aos_utc           DATETIME          NOT NULL,
  tca_utc           DATETIME          NOT NULL,
  los_utc           DATETIME          NOT NULL,
  max_elevation_deg DECIMAL(4,1)      NOT NULL,
  FOREIGN KEY (norad_id)   REFERENCES satellite (norad_id),
  FOREIGN KEY (station_id) REFERENCES ground_station (station_id)
);
INSERT INTO pass
SELECT pass_id, norad_id, station_id, aos_utc, tca_utc, los_utc, max_elevation_deg
FROM groundstation.pass
WHERE pass_type = 'FULL' AND aos_utc >= '2026-12-10' AND aos_utc < '2026-12-11';

CREATE TABLE memo (
  memo_id    INT AUTO_INCREMENT PRIMARY KEY,
  title      VARCHAR(100) NOT NULL,
  body       TEXT,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
);


SELECT 'ground_station' AS tbl, COUNT(*) AS n FROM ground_station
UNION ALL SELECT 'satellite', COUNT(*) FROM satellite
UNION ALL SELECT 'pass', COUNT(*) FROM pass
UNION ALL SELECT 'memo', COUNT(*) FROM memo;
SQL
echo
echo "연습 DB 준비 완료. 접속: docker exec -it gs-primary mariadb -uroot -prootpw study"
