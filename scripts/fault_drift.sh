#!/usr/bin/env bash
# 장애 재현 ①: Replica 데이터가 Primary와 어긋남 → 탐지 → 복구
#   A. 조용한 어긋남: Replica에서 직접 값을 바꿔도 복제는 멀쩡히 돈다. 검사 도구만 잡는다.
#   B. 어긋남이 복제를 멈춤: Replica에서 지운 행을 Primary가 수정하면 SQL 스레드가 1032 오류로 멈춘다.
# 각 단계 출력이 곧 기록이다. 실행 뒤 상태는 처음과 같다(일치).
set -uo pipefail
cd "$(dirname "$0")/.."
export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"
PY=.venv/bin/python
P() { docker exec -i gs-primary mariadb -uroot -prootpw groundstation -e "$1"; }
# 제주 변조는 sql_log_bin=0으로: Replica도 binlog를 쓰게 된 뒤(12/10 (5)) 그냥 쓰면 제주 binlog에
# Primary에 없는 GTID가 남아 이후 장애 전환 훈련을 방해한다. 이 재현은 "데이터 어긋남"만 본다.
J() { docker exec -i gs-replica-jeju mariadb -uroot -prootpw groundstation -e "SET sql_log_bin=0; $1"; }
slave() { docker exec -i gs-replica-jeju mariadb -uroot -prootpw -e "SHOW SLAVE STATUS\G" \
  | grep -E " Slave_IO_Running| Slave_SQL_Running:| Last_SQL_Errno| Last_SQL_Error| Gtid_IO_Pos"; }
step() { echo; echo "==================== $*"; }

step "A-0 시작 상태"
$PY -m app.check_consistency | tail -1

step "A-1 제주 Replica에서 직접 값 바꾸기 (운영자 실수·수동 수정 흉내)"
J "UPDATE pass SET max_elevation_deg = max_elevation_deg + 0.1 WHERE pass_id = 5;
   UPDATE satellite SET name = CONCAT(name, ' (edited)') WHERE norad_id = 22490;
   DELETE FROM telemetry_plain ORDER BY ts_utc LIMIT 1;"
echo "복제 상태는 여전히 정상:"; slave

step "A-2 탐지: check_consistency"
$PY -m app.check_consistency | grep -E "불일치|결과"; echo "종료 코드: ${PIPESTATUS[0]}"

step "A-3 위치 찾기: repair (diff만)"
$PY -m app.repair --replica replica-jeju

step "A-4 복구: repair --apply"
$PY -m app.repair --replica replica-jeju --apply | grep -E "복구|합계"
$PY -m app.check_consistency | tail -1

SID=$(P "SELECT MIN(schedule_id) FROM contact_schedule WHERE status='PLANNED';" | tail -1)
step "B-1 제주 Replica에서 예약 행 하나 삭제 (schedule_id=$SID)"
J "DELETE FROM contact_schedule WHERE schedule_id = $SID;"

step "B-2 Primary가 그 행을 수정 (교신 완료 처리) + 다른 쓰기 하나 더"
P "UPDATE contact_schedule SET status = 'DONE' WHERE schedule_id = $SID;
   UPDATE satellite SET priority = priority WHERE norad_id = 22490;"
sleep 2
echo "제주 복제 상태:"; slave
echo "서울 복제 상태(정상이어야 함):"
docker exec -i gs-replica-seoul mariadb -uroot -prootpw -e "SHOW SLAVE STATUS\G" | grep -E " Slave_SQL_Running:| Last_SQL_Errno"

step "B-3 탐지: check_consistency (제주 SQL 스레드 BAD)"
$PY -m app.check_consistency | grep -E "replica-jeju|결과" | head -3

step "B-4 원인 행 찾기: repair (diff만, 복제가 멈춰 기다림 시간초과 경고가 정상)"
$PY -m app.repair --replica replica-jeju --table contact_schedule --wait 3

step "B-5 복구: 빠진 행을 Primary 값으로 채운 뒤 복제 재시작"
$PY -m app.repair --replica replica-jeju --table contact_schedule --apply --wait 1 | grep -E "복구|합계"
docker exec -i gs-replica-jeju mariadb -uroot -prootpw -e "START SLAVE;"
sleep 2; slave
$PY -m app.check_consistency | tail -1

step "B-6 정리: 예약 상태 되돌리기(Primary에서, 복제로 전파)"
P "UPDATE contact_schedule SET status = 'PLANNED' WHERE schedule_id = $SID;"
sleep 1; $PY -m app.check_consistency | tail -1
