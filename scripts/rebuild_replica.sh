#!/usr/bin/env bash
# Replica 하나를 Primary의 논리 덤프로 다시 만든다. (복제를 이어 갈 binlog가 사라졌을 때 등)
#   1) Replica 복제 정지
#   2) Primary에서 mariadb-dump --single-transaction --gtid --master-data=1
#      → 덤프 시점의 GTID 위치(SET GLOBAL gtid_slave_pos)가 파일 안에 들어간다
#   3) Replica의 groundstation DB를 지우고 덤프 적재
#   4) 복제 재시작 → 덤프 시점 이후 변경만 받아 따라온다
# 사용법: scripts/rebuild_replica.sh replica-seoul
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"
NODE=${1:?replica-seoul 또는 replica-jeju}
C=gs-$NODE
mkdir -p backups
DUMP=backups/rebuild_${NODE}_$(date +%Y%m%d_%H%M%S).sql
now() { python3 -c 'import time; print(time.time())'; }
elapsed() { python3 -c "print(f'{$2-$1:.1f}')"; }

t0=$(now)
docker exec -i "$C" mariadb -uroot -prootpw -e "STOP SLAVE;"
echo "[1/4] $NODE 복제 정지"

docker exec gs-primary mariadb-dump -uroot -prootpw --single-transaction --gtid --master-data=1 \
  --routines --triggers --databases groundstation > "$DUMP"
t1=$(now)
echo "[2/4] 덤프 $(du -h "$DUMP" | cut -f1)  $(elapsed $t0 $t1)초  $(grep -o "gtid_slave_pos='[^']*'" "$DUMP")"

# Replica도 binlog를 쓰므로 지우기·적재는 sql_log_bin=0으로: Replica 자신의 GTID가 생기지 않게 한다
{ echo "SET sql_log_bin=0; DROP DATABASE IF EXISTS groundstation;"; cat "$DUMP"; } \
  | docker exec -i "$C" mariadb -uroot -prootpw
t2=$(now)
echo "[3/4] 적재 $(elapsed $t1 $t2)초"

docker exec -i "$C" mariadb -uroot -prootpw -e "START SLAVE;"
POS=$(docker exec -i gs-primary mariadb -uroot -prootpw -N -e "SELECT @@gtid_binlog_pos;")
docker exec -i "$C" mariadb -uroot -prootpw -N -e "SELECT MASTER_GTID_WAIT('$POS', 120);" >/dev/null
t3=$(now)
echo "[4/4] 복제 재시작, Primary 위치 $POS 까지 따라옴. 전체 $(elapsed $t0 $t3)초"
