"""두 운영자가 같은 지상국의 겹치는 통과를 '동시에' 예약하는 상황을 재현한다.

같은 지상국에서 시간이 겹치는 서로 다른 위성의 통과 두 개를 고르고,
세션 A가 겹침 확인 → (1초 쉼) → 삽입하는 사이에 세션 B가 0.3초 늦게 같은 일을 한다.

방식별 기대:
  naive                          : 둘 다 "겹침 없음"을 보고 삽입 → 이중 예약
  snapshot_trap (REPEATABLE READ): 잠금은 기다리지만 잠금 전 스냅샷을 봐서 → 이중 예약
  snapshot_trap (READ COMMITTED) : 문장마다 최신 커밋을 봐서 → B가 충돌 감지
  locked                         : 잠금 전에 일반 SELECT를 하지 않아서 → B가 충돌 감지

이 스크립트가 만든 예약(booked_by가 'race-'로 시작)만 관리자 계정으로 지운다.

사용법:
  python -m app.booking_race --trials 3
"""
import argparse
import os
import threading
import time

from app.db import connect
from app.schedule import book_pass

ROOT = {"user": "root", "password": os.getenv("GS_ROOT_PASSWORD", "rootpw")}

SCENARIOS = [
    ("naive", None),
    ("snapshot_trap", "REPEATABLE READ"),
    ("snapshot_trap", "READ COMMITTED"),
    ("locked", None),
]


def pick_overlapping_pair(cur):
    """같은 지상국, 다른 위성, 시간이 겹치고, 주변에 다른 예약이 없는 통과 두 개."""
    cur.execute(
        "SELECT a.pass_id, b.pass_id, a.station_id FROM pass a JOIN pass b "
        "  ON a.station_id = b.station_id AND a.norad_id < b.norad_id "
        " AND a.aos_utc < b.los_utc AND b.aos_utc < a.los_utc "
        "WHERE a.pass_type = 'FULL' AND b.pass_type = 'FULL' "
        "AND NOT EXISTS (SELECT 1 FROM contact_schedule c WHERE c.station_id = a.station_id "
        "  AND c.start_utc < GREATEST(a.los_utc, b.los_utc) + INTERVAL 1 HOUR "
        "  AND c.end_utc > LEAST(a.aos_utc, b.aos_utc) - INTERVAL 1 HOUR) "
        "ORDER BY a.aos_utc LIMIT 1"
    )
    return cur.fetchone()


def clear_race_rows():
    conn = connect("primary", **ROOT)
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM contact_schedule WHERE booked_by LIKE 'race-%'")
        conn.commit()
    finally:
        conn.close()


def run_once(pass_a, pass_b, mode, isolation):
    results = {}

    def worker(name, pass_id, delay):
        time.sleep(delay)
        conn = connect("primary")
        try:
            t = time.perf_counter()
            status, _ = book_pass(conn, pass_id, f"race-{name}", mode=mode,
                                  isolation=isolation, hold_s=1.0)
            results[name] = (status, time.perf_counter() - t)
        finally:
            conn.close()

    threads = [
        threading.Thread(target=worker, args=("A", pass_a, 0.0)),
        threading.Thread(target=worker, args=("B", pass_b, 0.3)),
    ]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    return results


def count_double_bookings(cur, station_id):
    cur.execute(
        "SELECT COUNT(*) FROM contact_schedule a JOIN contact_schedule b "
        "  ON a.station_id = b.station_id AND a.schedule_id < b.schedule_id "
        " AND a.start_utc < b.end_utc AND b.start_utc < a.end_utc "
        "WHERE a.station_id = %s AND a.status = 'PLANNED' AND b.status = 'PLANNED'",
        (station_id,),
    )
    return cur.fetchone()[0]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--trials", type=int, default=3)
    args = parser.parse_args()

    clear_race_rows()
    conn = connect("primary")
    with conn.cursor() as cur:
        pair = pick_overlapping_pair(cur)
    conn.commit()
    if pair is None:
        raise SystemExit("겹치는 통과 쌍이 없다. 적재를 먼저 실행할 것")
    pass_a, pass_b, station_id = pair
    print(f"대상: 지상국 {station_id}, 통과 {pass_a} · {pass_b} (서로 겹침)\n")
    print(f"{'방식':<16}{'격리수준':<17}{'시도':>4}  {'A':<8}{'B':<10}{'B 소요':>7}  이중 예약")

    for mode, isolation in SCENARIOS:
        for trial in range(1, args.trials + 1):
            clear_race_rows()
            res = run_once(pass_a, pass_b, mode, isolation)
            with conn.cursor() as cur:
                doubles = count_double_bookings(cur, station_id)
            conn.commit()
            print(f"{mode:<16}{(isolation or 'REPEATABLE READ'):<17}{trial:>4}  "
                  f"{res['A'][0]:<8}{res['B'][0]:<10}{res['B'][1]:>6.2f}s  "
                  f"{'예 (' + str(doubles) + ')' if doubles else '아니오'}")
    clear_race_rows()
    conn.close()


if __name__ == "__main__":
    main()
