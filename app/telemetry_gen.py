"""가상 텔레메트리 생성: 저장된 온전한 통과(FULL)마다 AOS~LOS 동안 1초에 한 행.

실제 위성 텔레메트리가 아니라 실험용 합성값이다.
- 전압: 7.4V 근처, 통과마다 조금씩 다름
- 온도: 통과 진행에 따라 천천히 변함
- 수신 세기(RSSI): 통과 가운데(최대 앙각 근처)에서 가장 강함

두 테이블(telemetry: 파티션, telemetry_plain: 파티션 없음)에 같은 행을 넣는다.
--reset 은 두 테이블을 비우고, telemetry의 일 단위 파티션을 데이터 날짜 범위에 맞춰 다시 만든다
(관리자 계정 필요. 적재 계정 gs_app에는 TRUNCATE·ALTER 권한이 없다).

사용법:
  python -m app.telemetry_gen --reset
"""
import argparse
import math
import os
import random
import time
from datetime import date, timedelta

from app.db import connect

ROOT = {"user": "root", "password": os.getenv("GS_ROOT_PASSWORD", "rootpw")}
TABLES = ("telemetry", "telemetry_plain")
BATCH = 5000


def partition_ddl(first_day: date, last_day: date):
    """first_day~last_day 일 단위 파티션 + pmax 를 만드는 ALTER 문. 순수 함수."""
    parts = []
    d = first_day
    while d <= last_day:
        nxt = d + timedelta(days=1)
        parts.append(f"PARTITION p{d:%Y%m%d} VALUES LESS THAN (TO_DAYS('{nxt:%Y-%m-%d}'))")
        d = nxt
    parts.append("PARTITION pmax VALUES LESS THAN MAXVALUE")
    return "ALTER TABLE telemetry PARTITION BY RANGE (TO_DAYS(ts_utc)) (\n  " + ",\n  ".join(parts) + "\n)"


def samples(pass_row, rng):
    """통과 하나의 1초 간격 텔레메트리 행들."""
    pass_id, norad_id, station_id, aos, los = pass_row
    total = max(int((los - aos).total_seconds()), 1)
    base_v = 7.4 + rng.uniform(-0.15, 0.15)
    base_t = rng.uniform(5.0, 25.0)
    for i in range(total + 1):
        frac = i / total
        yield (
            norad_id,
            station_id,
            aos + timedelta(seconds=i),
            pass_id,
            round(base_v + rng.gauss(0, 0.02), 2),
            round(base_t + 3.0 * frac + rng.gauss(0, 0.2), 1),
            round(-115.0 + 25.0 * math.sin(math.pi * frac) + rng.gauss(0, 1.0), 1),
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="두 테이블을 비우고 파티션을 다시 짠다")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    rng = random.Random(args.seed)

    conn = connect("primary", **ROOT)
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT pass_id, norad_id, station_id, aos_utc, los_utc FROM pass "
                "WHERE pass_type = 'FULL' ORDER BY aos_utc, pass_id"
            )
            passes = cur.fetchall()
            if not passes:
                raise SystemExit("통과가 없다. 적재를 먼저 실행할 것")

            if args.reset:
                for t in TABLES:
                    cur.execute(f"TRUNCATE TABLE {t}")
                first, last = passes[0][3].date(), max(p[4] for p in passes).date()
                cur.execute(partition_ddl(first, last))
                print(f"파티션: p{first:%Y%m%d} ~ p{last:%Y%m%d} + pmax")

            started = time.perf_counter()
            total, batch = 0, []

            def flush():
                for t in TABLES:
                    cur.executemany(
                        f"INSERT INTO {t} (norad_id, station_id, ts_utc, pass_id, voltage_v, "
                        "temp_c, rssi_dbm) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                        batch,
                    )
                conn.commit()

            for p in passes:
                for row in samples(p, rng):
                    batch.append(row)
                    if len(batch) >= BATCH:
                        flush()
                        total += len(batch)
                        batch = []
            if batch:
                flush()
                total += len(batch)
        print(f"통과 {len(passes)}건 → 테이블마다 {total:,}행 ({time.perf_counter() - started:.1f}초)")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
