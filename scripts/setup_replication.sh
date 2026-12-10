#!/usr/bin/env bash
# Primary → Replica 2대 GTID 복제를 구성하고 스키마를 Primary에 적용한다.
# 순서가 중요하다:
#   1) 복제 계정은 binlog에 남기지 않고 Primary에만 만든다 (sql_log_bin=0).
#   2) Primary의 현재 GTID 위치를 읽어 Replica의 시작점으로 지정한다.
#      → 컨테이너 초기화 때 생긴 이벤트를 Replica가 다시 실행하지 않는다.
#   3) 복제를 시작한 뒤 스키마를 Primary에 적용하면 Replica로 전달된다.
set -euo pipefail
cd "$(dirname "$0")/.."

ROOT_PW=rootpw
REPL_USER=repl
REPL_PW=repl_pw

sql() { # sql <container> <query>
  docker exec -i "$1" mariadb -uroot -p"$ROOT_PW" -N -e "$2"
}

echo "[1/4] 모든 노드에 복제 계정 생성 (Replica에도: 승격되면 다른 노드가 이 계정으로 접속한다)"
for node in gs-primary gs-replica-seoul gs-replica-jeju; do
  sql "$node" "SET sql_log_bin=0;
    CREATE USER IF NOT EXISTS '$REPL_USER'@'%' IDENTIFIED BY '$REPL_PW';
    GRANT REPLICATION SLAVE ON *.* TO '$REPL_USER'@'%';"
done

GTID_POS=$(sql gs-primary "SELECT @@gtid_binlog_pos;")
echo "[2/4] Primary GTID 위치: '${GTID_POS}'"

for replica in gs-replica-seoul gs-replica-jeju; do
  echo "[3/4] $replica 복제 시작"
  sql "$replica" "STOP SLAVE; RESET SLAVE ALL;
    SET GLOBAL gtid_slave_pos = '${GTID_POS}';
    CHANGE MASTER TO
      MASTER_HOST='primary', MASTER_PORT=3306,
      MASTER_USER='$REPL_USER', MASTER_PASSWORD='$REPL_PW',
      MASTER_USE_GTID=slave_pos;
    START SLAVE;"
done

echo "[4/4] Primary에 스키마 적용"
docker exec -i gs-primary mariadb -uroot -p"$ROOT_PW" < db/schema.sql

sleep 2
for replica in gs-replica-seoul gs-replica-jeju; do
  echo "--- $replica 상태"
  docker exec -i "$replica" mariadb -uroot -p"$ROOT_PW" -e "SHOW SLAVE STATUS\G" \
    | grep -E "Slave_IO_Running|Slave_SQL_Running:|Seconds_Behind_Master|Last_Error"
done
