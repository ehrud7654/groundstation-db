#!/usr/bin/env bash
# 장애 전환(failover) 훈련: 대전 Primary가 갑자기 죽었을 때 서울 Replica를 새 Primary로 올린다.
#
#   1) 일부러 상황을 만든다 (비동기 복제에서 실제로 생기는 일)
#      - 제주는 조금 뒤처짐: 제주 IO 스레드를 멈춘 채 W1 기록 → 서울만 W1을 받음
#      - Primary에만 있는 트랜잭션: 서울 IO 스레드도 멈춘 채 X 기록 → 어느 Replica에도 없음
#      - Primary 강제 종료 (docker kill)
#   2) 승격 대상 고르기: Replica 중 GTID가 가장 앞선 노드 (서울)
#   3) 서울 승격(복제 해제, read_only 해제) → 제주가 서울을 따라가며 빠진 W1을 받는지 확인
#   4) 앱이 새 Primary에 쓸 수 있는지 확인 → 여기까지가 전환 시간
#   5) 옛 Primary 재기동: read_only가 꺼진 채(쓰기 가능) 올라오는지 확인 — 두 Primary(split-brain) 위험
#   6) 옛 Primary를 서울의 Replica로 붙이면 X 때문에 거부되는지 확인 → X를 꺼내 검토 후
#      새 Primary에 다시 적용하고, 옛 Primary는 서울 덤프로 재구축
#   7) 계획된 전환(switchover)으로 대전을 다시 Primary로 → 데이터 손실 0 확인
# 끝나면 원래 구성(대전 Primary, 서울·제주 Replica)과 원래 값으로 돌아온다.
set -uo pipefail
cd "$(dirname "$0")/.."
export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"
PY=.venv/bin/python
ALL="contact_schedule ground_station pass satellite telemetry telemetry_plain tle"

q()   { docker exec -i "gs-$1" mariadb -uroot -prootpw -N groundstation -e "$2"; }
qs()  { docker exec -i "gs-$1" mariadb -uroot -prootpw -e "SHOW SLAVE STATUS\G"; }   # \G는 -N 없이 (필드 이름 필요)
now() { python3 -c 'import time; print(time.time())'; }
el()  { python3 -c "print(f'{$2-$1:.2f}')"; }
st()  { qs "$1" | grep -E "Slave_IO_Running|Slave_SQL_Running:|Last_IO_Errno|Last_IO_Error:|Gtid_IO_Pos" | sed 's/^ */    /'; }
prio(){ q "$1" "SELECT GROUP_CONCAT(CONCAT(norad_id,'=',priority) ORDER BY norad_id) FROM satellite WHERE norad_id IN (22490, 25397)"; }
gtid(){ q "$1" "SELECT CONCAT('binlog=', @@gtid_binlog_pos, '  slave=', @@gtid_slave_pos)"; }
attach() { # attach <node> <master_host> <slave_pos|current_pos>
  q "$1" "STOP SLAVE; CHANGE MASTER TO MASTER_HOST='$2', MASTER_PORT=3306, MASTER_USER='repl', MASTER_PASSWORD='repl_pw', MASTER_USE_GTID=$3; START SLAVE;"
}
same3() { # 세 노드 전 테이블 해시 비교
  a=$($PY -m app.fingerprint --port 3311 $ALL); b=$($PY -m app.fingerprint --port 3312 $ALL); c=$($PY -m app.fingerprint --port 3313 $ALL)
  [ "$a" = "$b" ] && [ "$b" = "$c" ] && echo "세 노드 전 테이블 일치" || { echo "불일치"; diff <(echo "$a") <(echo "$b"); diff <(echo "$b") <(echo "$c"); }
}

echo "== 1. 상황 만들기"
q primary "UPDATE satellite SET priority = 5 WHERE norad_id IN (22490, 25397)"   # 기준점: 세 노드 모두 받음
sleep 1
q replica-jeju "STOP SLAVE IO_THREAD"
q primary "UPDATE satellite SET priority = 4 WHERE norad_id = 22490"             # W1: 서울만 받음
sleep 1
q replica-seoul "STOP SLAVE IO_THREAD"
q primary "UPDATE satellite SET priority = 3 WHERE norad_id = 25397"             # X: Primary에만
X_GTID=$(q primary "SELECT @@gtid_binlog_pos")
echo "Primary $(gtid primary)   우선순위 $(prio primary)"
echo "서울    $(gtid replica-seoul)   우선순위 $(prio replica-seoul)"
echo "제주    $(gtid replica-jeju)   우선순위 $(prio replica-jeju)"
docker kill gs-primary >/dev/null
T_FAIL=$(now)
echo "!! Primary 강제 종료 (X=$X_GTID 는 어느 Replica에도 전달되지 않음)"

echo "== 2. 승격 대상 고르기 (Gtid_IO_Pos가 가장 앞선 Replica)"
for r in replica-seoul replica-jeju; do echo "  $r $(qs $r | grep Gtid_IO_Pos | awk '{print $2}')"; done

echo "== 3. 서울 승격, 제주를 서울에 연결"
T0=$(now)
q replica-seoul "STOP SLAVE; RESET SLAVE ALL; SET GLOBAL read_only = OFF;"
attach replica-jeju replica-seoul slave_pos
POS=$(q replica-seoul "SELECT @@gtid_binlog_pos")
R=$(q replica-jeju "SELECT MASTER_GTID_WAIT('$POS', 20)")
echo "제주: 서울 위치 $POS 까지 따라옴=$([ "$R" = 0 ] && echo 예 || echo "아니오($R)")  우선순위 $(prio replica-jeju)"
st replica-jeju

echo "== 4. 앱이 새 Primary(서울)에 쓰기"
docker exec -i gs-replica-seoul mariadb -ugs_app -pgs_app_pw -N groundstation -e \
  "UPDATE ground_station SET setup_margin_s = setup_margin_s WHERE station_id = 1; SELECT 'gs_app 쓰기 성공'"
T1=$(now)
echo "전환 실행 시간(승격 시작 → 앱 쓰기 성공) $(el $T0 $T1)초 / Primary 종료부터 $(el $T_FAIL $T1)초 (감지 시간은 운영 정책에 따라 추가)"
echo "잃은 트랜잭션: X (25397 우선순위 3) — 새 Primary 우선순위 $(prio replica-seoul)"

echo "== 5. 옛 Primary 재기동"
docker start gs-primary >/dev/null
for _ in $(seq 1 60); do docker exec gs-primary healthcheck.sh --connect --innodb_initialized >/dev/null 2>&1 && break; sleep 1; done
echo "재기동 직후 read_only = $(q primary "SELECT @@read_only")  ← 0이면 앱이 옛 주소로 계속 쓸 수 있음 (두 Primary)"
q primary "SET GLOBAL read_only = ON"
echo "즉시 read_only = ON 으로 막음"

echo "== 6. 옛 Primary를 서울의 Replica로 붙여 보기 (current_pos)"
attach primary replica-seoul current_pos
sleep 3
st primary
echo "-- Primary에만 있던 트랜잭션 X 내용 (옛 Primary binlog)"
LASTBIN=$(q primary "SHOW BINARY LOGS" | cut -f1 | sed 's|^|/var/lib/mysql/|' | tr '\n' ' ')
D=${X_GTID%-*}; N=${X_GTID##*-}
docker exec gs-primary mariadb-binlog -v --start-position="$D-$((N-1))" --stop-position="$X_GTID" $LASTBIN 2>/dev/null \
  | grep -E "^### " | head -14
echo "-- 검토 결과 유효한 변경으로 보고 새 Primary(서울)에 다시 적용"
q replica-seoul "UPDATE satellite SET priority = 3 WHERE norad_id = 25397"
echo "-- 옛 Primary는 서울 덤프로 재구축 (X가 남은 binlog는 RESET MASTER로 버림)"
T0=$(now)
q primary "STOP SLAVE; RESET MASTER;"
attach primary replica-seoul slave_pos >/dev/null; q primary "STOP SLAVE"
docker exec gs-replica-seoul mariadb-dump -uroot -prootpw --single-transaction --gtid --master-data=1 \
  --routines --triggers --databases groundstation > backups/failover_rebuild.sql
{ echo "SET sql_log_bin=0; DROP DATABASE IF EXISTS groundstation;"; cat backups/failover_rebuild.sql; } \
  | docker exec -i gs-primary mariadb -uroot -prootpw
q primary "START SLAVE"
POS=$(q replica-seoul "SELECT @@gtid_binlog_pos")
q primary "SELECT MASTER_GTID_WAIT('$POS', 30)" >/dev/null
T1=$(now)
echo "재구축 $(el $T0 $T1)초 ($(du -h backups/failover_rebuild.sql | cut -f1))"
st primary
same3

echo "== 7. 계획된 전환: 대전을 다시 Primary로"
T0=$(now)
q replica-seoul "SET GLOBAL read_only = ON"                         # 새 쓰기를 막고
POS=$(q replica-seoul "SELECT @@gtid_binlog_pos")
q primary "SELECT MASTER_GTID_WAIT('$POS', 30)" >/dev/null           # 대전이 마지막까지 받으면
q replica-jeju "SELECT MASTER_GTID_WAIT('$POS', 30)" >/dev/null
q primary "STOP SLAVE; RESET SLAVE ALL; SET GLOBAL read_only = OFF;"  # 대전 승격
attach replica-seoul primary slave_pos
attach replica-jeju primary slave_pos
q primary "UPDATE satellite SET priority = 5 WHERE norad_id IN (22490, 25397)"   # 원래 값으로
POS=$(q primary "SELECT @@gtid_binlog_pos")
for r in replica-seoul replica-jeju; do q $r "SELECT MASTER_GTID_WAIT('$POS', 30)" >/dev/null; done
T1=$(now)
echo "계획된 전환 $(el $T0 $T1)초 (쓰기 중단 → 복제 재연결 → 확인 쓰기 전파)"
st replica-seoul; st replica-jeju
$PY -m app.check_consistency | tail -1
