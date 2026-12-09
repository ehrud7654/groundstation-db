"""지상국 교신 스케줄: 통과(pass) 중 실제로 교신할 것을 골라 예약한다.

제약: 안테나 1개는 한 번에 위성 1개만 추적한다. 같은 지상국에서
  [start - 여유, end + 여유] 가 겹치는 예약은 둘 수 없다 (여유 = ground_station.setup_margin_s).

같은 통과를 두 번 예약하는 것은 UNIQUE(pass_id)로 막는다.
"시간이 겹치는 다른 통과"는 UNIQUE로 표현할 수 없으므로, 예약 트랜잭션이
지상국 행을 SELECT ... FOR UPDATE로 잠가 같은 지상국의 예약을 한 줄로 세운 뒤 겹침을 확인한다.

주의 (REPEATABLE READ 스냅샷 함정):
  InnoDB는 트랜잭션의 첫 일반 SELECT에서 스냅샷을 만든다. 잠금을 얻기 전에 일반 SELECT를
  한 번이라도 하면, 잠금을 기다리는 사이 다른 트랜잭션이 커밋한 예약이 겹침 확인에 보이지 않는다.
  그래서 잠금 전에는 잠금 읽기(LOCK IN SHARE MODE / FOR UPDATE)만 쓴다.
  app/booking_race.py가 이 함정을 실제로 재현한다.

사용법:
  python -m app.schedule --from 2026-12-10T00:00:00 --hours 48
"""
import argparse
import time
from collections import Counter
from datetime import datetime, timedelta

import pymysql

from app.db import connect

MODES = ("naive", "snapshot_trap", "locked")


def overlaps(a_start, a_end, b_start, b_end, margin_s=0):
    """두 구간이 여유 시간까지 포함해 겹치는가. 순수 함수."""
    m = timedelta(seconds=margin_s)
    return a_start < b_end + m and b_start < a_end + m


def book_pass(conn, pass_id, booked_by, mode="locked", isolation=None, hold_s=0.0):
    """통과 하나를 예약한다. 반환: ('BOOKED', schedule_id) / ('CONFLICT', 겹친 schedule_id) /
    ('DUPLICATE', None) / ('MISSING', None).

    mode
      locked        : 지상국 행 잠금 후 겹침 확인 (올바른 방법)
      naive         : 잠금 없이 확인 후 삽입 (경쟁 시 이중 예약 가능)
      snapshot_trap : 일반 SELECT를 먼저 한 뒤 잠금 (잠가도 오래된 스냅샷을 봄)
    hold_s: 겹침 확인과 삽입 사이에 일부러 쉬는 시간 (경쟁 재현용)
    """
    if mode not in MODES:
        raise ValueError(mode)
    with conn.cursor() as cur:
        if isolation:
            cur.execute(f"SET TRANSACTION ISOLATION LEVEL {isolation}")
        cur.execute("START TRANSACTION")
        try:
            if mode == "snapshot_trap":
                # 무심코 한 일반 조회. 여기서 스냅샷이 만들어진다
                cur.execute("SELECT COUNT(*) FROM contact_schedule")
                cur.fetchone()

            lock = "" if mode == "naive" else " LOCK IN SHARE MODE"
            cur.execute(
                "SELECT p.station_id, p.norad_id, p.aos_utc, p.los_utc, s.priority "
                "FROM pass p JOIN satellite s USING (norad_id) WHERE p.pass_id = %s" + lock,
                (pass_id,),
            )
            row = cur.fetchone()
            if row is None:
                conn.rollback()
                return ("MISSING", None)
            station_id, norad_id, start, end, priority = row

            lock = "" if mode == "naive" else " FOR UPDATE"
            cur.execute(
                "SELECT setup_margin_s FROM ground_station WHERE station_id = %s" + lock,
                (station_id,),
            )
            margin = cur.fetchone()[0]

            cur.execute(
                "SELECT schedule_id FROM contact_schedule "
                "WHERE station_id = %s AND status = 'PLANNED' "
                "AND start_utc < %s + INTERVAL %s SECOND AND end_utc + INTERVAL %s SECOND > %s "
                "LIMIT 1",
                (station_id, end, margin, margin, start),
            )
            clash = cur.fetchone()
            if clash:
                conn.rollback()
                return ("CONFLICT", clash[0])

            if hold_s:
                time.sleep(hold_s)

            cur.execute(
                "INSERT INTO contact_schedule "
                "(pass_id, station_id, norad_id, start_utc, end_utc, priority, booked_by) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (pass_id, station_id, norad_id, start, end, priority, booked_by),
            )
            schedule_id = cur.lastrowid
            conn.commit()
            return ("BOOKED", schedule_id)
        except pymysql.err.IntegrityError as e:
            conn.rollback()
            if e.args[0] == 1062:  # UNIQUE(pass_id): 이미 예약된 통과
                return ("DUPLICATE", None)
            raise
        except Exception:
            conn.rollback()
            raise


def candidate_passes(cur, t_from, t_to):
    """예약 후보: 구간 안의 온전한 통과 중 아직 예약 안 된 것. 우선순위 → 최대 앙각 → 시각 순."""
    cur.execute(
        "SELECT p.pass_id FROM pass p "
        "JOIN satellite s USING (norad_id) "
        "LEFT JOIN contact_schedule c ON c.pass_id = p.pass_id "
        "WHERE p.aos_utc >= %s AND p.aos_utc < %s AND p.pass_type = 'FULL' "
        "AND c.schedule_id IS NULL "
        "ORDER BY s.priority, p.max_elevation_deg DESC, p.aos_utc",
        (t_from, t_to),
    )
    return [r[0] for r in cur.fetchall()]


def plan(t_from, t_to, booked_by="scheduler"):
    """우선순위가 높은 통과부터 하나씩 예약한다. 예약마다 별도 트랜잭션이라
    스케줄러 여러 개가 동시에 돌아도 지상국 잠금 덕분에 겹치지 않는다."""
    conn = connect("primary")
    try:
        with conn.cursor() as cur:
            ids = candidate_passes(cur, t_from, t_to)
        conn.commit()
        result = Counter()
        for pid in ids:
            status, _ = book_pass(conn, pid, booked_by, mode="locked")
            result[status] += 1
        return len(ids), result
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--from", dest="t_from", required=True, help="UTC, 예: 2026-12-10T00:00:00")
    parser.add_argument("--hours", type=float, default=48)
    parser.add_argument("--by", default="scheduler")
    args = parser.parse_args()
    t_from = datetime.fromisoformat(args.t_from)
    t_to = t_from + timedelta(hours=args.hours)
    n, result = plan(t_from, t_to, args.by)
    print(f"후보 {n}건 → 예약 {result['BOOKED']}, 겹쳐서 제외 {result['CONFLICT']}, "
          f"이미 예약 {result['DUPLICATE']}")


if __name__ == "__main__":
    main()
