#!/usr/bin/env bash
# 장애 재현 ②: Replica 사이트 정지
#   A. 서울 Replica가 꺼진 동안 Primary에 대량 적재 → 다시 켜면 밀린 binlog를 받아 따라잡는다
#   B. 꺼진 동안 Primary가 binlog를 지워 버리면(보존 기간 초과 흉내) → 1236 오류로 따라잡지 못함
#      → 덤프로 Replica 재구축 (scripts/rebuild_replica.sh)
set -uo pipefail
cd "$(dirname "$0")/.."
export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"
PY=.venv/bin/python
P() { docker exec -i gs-primary mariadb -uroot -prootpw -N -e "$1"; }
S() { docker exec -i gs-replica-seoul mariadb -uroot -prootpw -N -e "$1"; }
slave() { docker exec -i gs-replica-seoul mariadb -uroot -prootpw -e "SHOW SLAVE STATUS\G" \
  | grep -E " Slave_IO_Running| Slave_SQL_Running:| Seconds_Behind_Master| Last_IO_Errno| Last_IO_Error| Gtid_Slave_Pos"; }
binlog_bytes() { P "SHOW BINARY LOGS;" | awk '{s+=$2} END {print s}'; }
now() { python3 -c 'import time; print(time.time())'; }
elapsed() { python3 -c "print(f'{$2-$1:.1f}')"; }
start_seoul() {
  docker start gs-replica-seoul >/dev/null
  until [ "$(docker inspect -f '{{.State.Health.Status}}' gs-replica-seoul)" = healthy ]; do sleep 0.5; done
}
step() { echo; echo "==================== $*"; }

step "A-0 시작 상태"
$PY -m app.check_consistency | tail -1

step "A-1 서울 Replica 정지 (사이트 장애)"
docker stop gs-replica-seoul >/dev/null; echo "stopped"
B0=$(binlog_bytes); G0=$(P "SELECT @@gtid_binlog_pos;")

step "A-2 정지 중 Primary에 대량 쓰기: 텔레메트리 재생성(두 테이블 61만 행) + 교신 상태 변경"
$PY -m app.telemetry_gen --reset | tail -1
P "UPDATE groundstation.contact_schedule SET status='DONE' WHERE start_utc < '2026-12-10 06:00:00';"
B1=$(binlog_bytes); G1=$(P "SELECT @@gtid_binlog_pos;")
echo "밀린 변경: GTID $G0 → $G1, binlog $(( (B1 - B0) / 1024 / 1024 )) MiB"
echo "정지 중 검사:"; $PY -m app.check_consistency | grep -E "^replica-|결과"

step "A-3 서울 재기동 → 따라잡기 측정"
t0=$(now); start_seoul; t1=$(now)
echo "컨테이너 healthy까지 $(elapsed $t0 $t1)초"
slave
S "SELECT MASTER_GTID_WAIT('$G1', 300);" >/dev/null; t2=$(now)
echo "재기동 후 $G1 까지 따라잡기: $(elapsed $t1 $t2)초"
$PY -m app.check_consistency | tail -1

step "B-1 서울 다시 정지 → 그 사이 Primary 쓰기 → binlog 회전 후 지우기(PURGE)"
docker stop gs-replica-seoul >/dev/null
P "UPDATE groundstation.contact_schedule SET status='PLANNED' WHERE status='DONE';"
P "FLUSH BINARY LOGS;"
CUR=$(P "SHOW MASTER STATUS;" | awk '{print $1}')
# 바로 지우면 "may be needed for crash recovery (XID)"로 거부된다: InnoDB 체크포인트가
# 직전 binlog의 트랜잭션을 다 반영할 때까지 그 파일을 지키기 때문. 지워질 때까지 1초마다 다시 시도한다.
for i in $(seq 1 30); do
  P "PURGE BINARY LOGS TO '$CUR';" 2>/dev/null
  [ "$(P "SHOW BINARY LOGS;" | head -1 | awk '{print $1}')" = "$CUR" ] && { echo "PURGE 성공 (${i}번째 시도)"; break; }
  sleep 1
done
echo "남은 binlog:"; P "SHOW BINARY LOGS;"

step "B-2 서울 재기동 → 필요한 binlog가 없어 따라잡기 실패"
start_seoul; sleep 3; slave; echo "(서울의 groundstation 데이터는 정지 전 상태에 머물러 있다)"

step "B-3 탐지: check_consistency"
$PY -m app.check_consistency | grep -E "replica-seoul  |결과"

step "B-4 복구: 덤프로 서울 Replica 재구축"
./scripts/rebuild_replica.sh replica-seoul
slave
$PY -m app.check_consistency | tail -1
