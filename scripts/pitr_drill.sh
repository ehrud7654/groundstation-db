#!/usr/bin/env bash
# 백업·복구 훈련: 운영자가 실수로 DELETE를 실행했을 때 사고 직전 시점으로 되살린다 (PITR).
#
#   1) 전체 백업 두 가지: 논리(mariadb-dump) / 물리(mariadb-backup). 각각 백업 시점 GTID를 기록
#   2) 백업 뒤 정상 작업: 예약 20건을 DONE으로 변경            ← 백업만으로 복구하면 잃는 변경
#   3) 사고: root로 DELETE FROM contact_schedule (WHERE 없이)
#   4) 사고 뒤 정상 작업: 위성 우선순위 변경                     ← 운영 서버째 되돌리면 잃는 변경
#   5) 복구용 임시 서버에 백업 복원 → binlog를 백업 GTID 다음부터 사고 직전 GTID까지 재생
#      (mariadb-binlog: --start-position GTID는 그 다음부터, --stop-position GTID는 그것까지 포함)
#   6) 두 방식의 복원 결과가 사고 직전 운영 데이터와 같은지 내용 해시로 확인
#   7) 임시 서버에서 지워진 행만 꺼내 운영 서버에 INSERT IGNORE → 복제로 Replica에도 전파
#
# 운영 서버 전체를 백업 시점으로 되돌리지 않는 이유: 사고 뒤의 정상 변경(4)까지 사라지고,
# Replica 두 대도 다시 만들어야 한다. 옆에서 복원해 필요한 행만 옮기면 운영은 멈추지 않는다.
# 끝나면 바꾼 값을 되돌리고 임시 서버를 지운다 (다시 실행 가능).
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"
PY=.venv/bin/python
NET=groundstation-db_default
IMG=mariadb:11.4
TS=$(date +%Y%m%d_%H%M%S)
BK=backups/pitr_$TS
mkdir -p "$BK"

P()  { docker exec -i gs-primary mariadb -uroot -prootpw -N groundstation -e "$1"; }
now() { python3 -c 'import time; print(time.time())'; }
el()  { python3 -c "print(f'{$2-$1:.2f}')"; }
fp()  { $PY -m app.fingerprint --port "$1" contact_schedule | cut -d' ' -f2-; }
wait_up() { # wait_up <container>
  # 새 서버는 이미지의 healthcheck.sh로 초기화 완료까지 기다린다. 물리 복원 서버는 초기화를 건너뛰고
  # healthcheck 전용 계정도 없으므로(백업에 안 들어감) root 접속으로 확인한다 — 첫 실행에서 여기서 막혔다.
  for _ in $(seq 1 60); do
    if [ "$1" = gs-recovery-physical ]; then
      docker exec "$1" mariadb -uroot -prootpw -e "SELECT 1" >/dev/null 2>&1 && return 0
    else
      docker exec "$1" healthcheck.sh --connect --innodb_initialized >/dev/null 2>&1 && return 0
    fi
    sleep 1
  done; echo "$1 기동 실패"; exit 1
}
cleanup() {
  docker rm -f gs-recovery-logical gs-recovery-physical >/dev/null 2>&1 || true
  docker volume rm -f gs-recovery-physical-data >/dev/null 2>&1 || true
}
cleanup
P "SELECT 1" >/dev/null
trap 'echo "!! 중간에 실패: 임시 서버(gs-recovery-*)는 남겨 둠. 운영 contact_schedule을 확인하고 임시 서버에서 행을 되돌릴 것"' ERR

echo "== 0. 준비"
IDS=$(P "SELECT GROUP_CONCAT(schedule_id) FROM (SELECT schedule_id FROM contact_schedule ORDER BY schedule_id LIMIT 20) t")
OLD_PRIO=$(P "SELECT priority FROM satellite WHERE norad_id = 22490")
echo "contact_schedule $(P "SELECT COUNT(*) FROM contact_schedule")행, 바꿀 예약 id: $IDS"

echo "== 1. 전체 백업"
t0=$(now)
docker exec gs-primary mariadb-dump -uroot -prootpw --single-transaction --gtid --master-data=2 \
  --routines --triggers --databases groundstation > "$BK/logical.sql"
t1=$(now)
BK_GTID_L=$(grep -oE "gtid_slave_pos='[^']*'" "$BK/logical.sql" | head -1 | cut -d"'" -f2)
echo "논리 백업  $(du -h "$BK/logical.sql" | cut -f1)  $(el $t0 $t1)초  GTID $BK_GTID_L"

t0=$(now)
docker exec gs-primary sh -c "rm -rf /tmp/pbk && mariadb-backup --backup --target-dir=/tmp/pbk -uroot -prootpw" > "$BK/physical_backup.log" 2>&1
t1=$(now)
docker cp -q gs-primary:/tmp/pbk "$BK/physical"
docker exec gs-primary rm -rf /tmp/pbk
BK_GTID_P=$(awk '{print $3}' "$BK/physical/mariadb_backup_binlog_info" 2>/dev/null || awk '{print $3}' "$BK/physical/xtrabackup_binlog_info")
echo "물리 백업  $(du -sh "$BK/physical" | cut -f1)  $(el $t0 $t1)초  GTID $BK_GTID_P  (인스턴스 전체: 모든 DB·계정 포함)"

echo "== 2. 백업 뒤 정상 작업: 예약 20건 DONE"
P "UPDATE contact_schedule SET status = 'DONE' WHERE schedule_id IN ($IDS)"
GOOD=$(fp 3311)
echo "사고 직전 contact_schedule (행 수, 해시) = $GOOD"

echo "== 3. 사고: DELETE FROM contact_schedule (WHERE 빠짐)"
T_ACC=$(now)
P "DELETE FROM contact_schedule"
ACC_GTID=$(P "SELECT @@gtid_binlog_pos")
D=${ACC_GTID%-*}; N=${ACC_GTID##*-}; STOP_GTID="$D-$((N-1))"
echo "사고 GTID $ACC_GTID → 복구는 $STOP_GTID 까지.  운영 contact_schedule $(P "SELECT COUNT(*) FROM contact_schedule")행"
sleep 1
for r in seoul jeju; do
  echo "  Replica $r: $(docker exec gs-replica-$r mariadb -uroot -prootpw -N -e "SELECT COUNT(*) FROM groundstation.contact_schedule")행 (복제가 사고도 그대로 따라 함)"
done

echo "== 4. 사고 뒤 정상 작업: 위성 22490 우선순위 $OLD_PRIO → 1"
P "UPDATE satellite SET priority = 1 WHERE norad_id = 22490"

BINLOGS=$(P "SHOW BINARY LOGS" | cut -f1 | sed 's|^|/var/lib/mysql/|' | tr '\n' ' ')
replay() { # replay <container> <start_gtid>
  docker exec gs-primary mariadb-binlog --start-position="$2" --stop-position="$STOP_GTID" \
    --database=groundstation $BINLOGS | docker exec -i "$1" mariadb -uroot -prootpw
}

echo "== 5-A. 논리 백업으로 복원 (임시 서버 gs-recovery-logical)"
t0=$(now)
docker run -d --name gs-recovery-logical --network $NET -p 3314:3306 -e MARIADB_ROOT_PASSWORD=rootpw $IMG --server-id=11 >/dev/null
wait_up gs-recovery-logical
t1=$(now)
docker exec -i gs-recovery-logical mariadb -uroot -prootpw < "$BK/logical.sql"
t2=$(now)
ONLY_BK=$(fp 3314); ONLY_BK_DONE=$(docker exec gs-recovery-logical mariadb -uroot -prootpw -N -e "SELECT COUNT(*) FROM groundstation.contact_schedule WHERE status='DONE'")
replay gs-recovery-logical "$BK_GTID_L"
t3=$(now)
REC_L=$(fp 3314)
echo "서버 기동 $(el $t0 $t1)초, 덤프 적재 $(el $t1 $t2)초, binlog 재생 $(el $t2 $t3)초"
echo "  백업만 복원: $ONLY_BK (DONE $ONLY_BK_DONE건 → 백업 뒤 변경 20건 없음)"
echo "  + binlog 재생: $REC_L  $([ "$REC_L" = "$GOOD" ] && echo '= 사고 직전과 같음' || echo '!= 사고 직전과 다름')"

echo "== 5-B. 물리 백업으로 복원 (임시 서버 gs-recovery-physical)"
t0=$(now)
docker volume create gs-recovery-physical-data >/dev/null
docker run --rm -v gs-recovery-physical-data:/var/lib/mysql -v "$PWD/$BK/physical":/bk $IMG \
  sh -c "mariadb-backup --prepare --target-dir=/bk >/dev/null 2>&1 && mariadb-backup --copy-back --target-dir=/bk >/dev/null 2>&1 && chown -R mysql:mysql /var/lib/mysql"
t1=$(now)
docker run -d --name gs-recovery-physical --network $NET -p 3315:3306 -v gs-recovery-physical-data:/var/lib/mysql $IMG --server-id=12 >/dev/null
wait_up gs-recovery-physical
t2=$(now)
replay gs-recovery-physical "$BK_GTID_P"
t3=$(now)
REC_P=$(fp 3315)
echo "prepare+copy-back $(el $t0 $t1)초, 서버 기동 $(el $t1 $t2)초, binlog 재생 $(el $t2 $t3)초"
echo "  + binlog 재생: $REC_P  $([ "$REC_P" = "$GOOD" ] && echo '= 사고 직전과 같음' || echo '!= 사고 직전과 다름')"

echo "== 6. 운영 서버에 지워진 행만 되돌리기"
t0=$(now)
docker exec gs-recovery-logical mariadb-dump -uroot -prootpw --no-create-info --insert-ignore --skip-triggers \
  groundstation contact_schedule | docker exec -i gs-primary mariadb -uroot -prootpw groundstation
POS=$(P "SELECT @@gtid_binlog_pos")
for r in seoul jeju; do docker exec gs-replica-$r mariadb -uroot -prootpw -N -e "SELECT MASTER_GTID_WAIT('$POS', 60)" >/dev/null; done
t1=$(now)
FIXED=$(fp 3311)
echo "행 되돌리기 + Replica 전파 $(el $t0 $t1)초 → 운영 $FIXED  $([ "$FIXED" = "$GOOD" ] && echo '= 사고 직전과 같음' || echo '!= 다름')"
echo "사고 뒤 변경 유지: 위성 22490 우선순위 = $(P "SELECT priority FROM satellite WHERE norad_id = 22490")"
echo "사고부터 복구 완료까지 (복원 두 번 포함) $(el $T_ACC $t1)초"
$PY -m app.check_consistency | tail -1

echo "== 정리: 바꾼 값 되돌리기, 임시 서버 삭제"
P "UPDATE contact_schedule SET status = 'PLANNED' WHERE schedule_id IN ($IDS); UPDATE satellite SET priority = $OLD_PRIO WHERE norad_id = 22490"
cleanup
rm -rf "$BK/physical"
$PY -m app.check_consistency | tail -1
