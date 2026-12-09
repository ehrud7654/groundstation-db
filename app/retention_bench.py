"""보존 기간 정리 실험: 가장 오래된 하루치 텔레메트리를 지우는 두 방법 비교.

  telemetry_plain : DELETE FROM ... WHERE ts_utc < 다음날
  telemetry       : ALTER TABLE ... DROP PARTITION p<날짜>

재는 것 (Primary 기준, ROW 형식 binlog):
  - 실행 시간
  - 지운 행 수
  - 생긴 binlog 크기 (SHOW BINARY LOGS 합계의 차이)
  - Replica 두 대가 그 변경까지 따라오는 데 걸린 시간 (MASTER_GTID_WAIT)
그리고 하루치 조회의 EXPLAIN PARTITIONS 로 파티션 프루닝을 확인한다.

먼저 python -m app.telemetry_gen --reset 으로 두 테이블을 같은 데이터로 채운다.

사용법:
  python -m app.retention_bench
"""
import os
import threading
import time
from datetime import timedelta

from app.db import connect

ROOT = {"user": "root", "password": os.getenv("GS_ROOT_PASSWORD", "rootpw")}
REPLICAS = ("replica-seoul", "replica-jeju")


def binlog_bytes(cur):
    cur.execute("SHOW BINARY LOGS")
    return sum(r[1] for r in cur.fetchall())


def wait_replicas(gtid_pos, t_done):
    """각 Replica가 gtid_pos까지 적용할 때까지 기다린 시간(Primary 완료 시점 기준)."""
    result = {}

    def worker(node):
        conn = connect(node, **ROOT)
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT MASTER_GTID_WAIT(%s, 600)", (gtid_pos,))
                ok = cur.fetchone()[0] == 0
            result[node] = (time.perf_counter() - t_done) if ok else None
        finally:
            conn.close()

    threads = [threading.Thread(target=worker, args=(n,)) for n in REPLICAS]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    return result


def measure(conn, label, sql):
    with conn.cursor() as cur:
        before = binlog_bytes(cur)
        t0 = time.perf_counter()
        cur.execute(sql)
        affected = cur.rowcount
        conn.commit()
        t_done = time.perf_counter()
        cur.execute("SELECT @@gtid_binlog_pos")
        pos = cur.fetchone()[0]
        after = binlog_bytes(cur)
    lag = wait_replicas(pos, t_done)
    return {
        "label": label,
        "seconds": t_done - t0,
        "rows": affected,
        "binlog": after - before,
        "replica": lag,
    }


def explain(cur, table, day):
    cur.execute(
        f"EXPLAIN PARTITIONS SELECT AVG(rssi_dbm) FROM {table} "
        "WHERE ts_utc >= %s AND ts_utc < %s",
        (day, day + timedelta(days=1)),
    )
    cols = [d[0] for d in cur.description]
    row = dict(zip(cols, cur.fetchone()))
    return row.get("partitions"), row.get("type"), row.get("key"), row.get("rows")


def main():
    conn = connect("primary", **ROOT)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM telemetry")
            n_part = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM telemetry_plain")
            n_plain = cur.fetchone()[0]
            if n_part == 0 or n_part != n_plain:
                raise SystemExit("두 테이블의 행 수가 다르거나 비어 있다. telemetry_gen --reset 먼저")
            cur.execute("SELECT DATE(MIN(ts_utc)) FROM telemetry")
            oldest = cur.fetchone()[0]
            cur.execute(
                "SELECT partition_name, table_rows FROM information_schema.partitions "
                "WHERE table_schema = DATABASE() AND table_name = 'telemetry' ORDER BY partition_ordinal_position"
            )
            parts = cur.fetchall()
            mid = oldest + timedelta(days=1)
            ex_part = explain(cur, "telemetry", mid)
            ex_plain = explain(cur, "telemetry_plain", mid)
        conn.commit()

        print(f"행 수: 두 테이블 각 {n_part:,}행")
        print("파티션(추정 행 수):", ", ".join(f"{p}={r}" for p, r in parts))
        print(f"\n== 하루치 조회 EXPLAIN ({mid})")
        print(f"telemetry       partitions={ex_part[0]} type={ex_part[1]} key={ex_part[2]} rows={ex_part[3]}")
        print(f"telemetry_plain partitions={ex_plain[0]} type={ex_plain[1]} key={ex_plain[2]} rows={ex_plain[3]}")

        nxt = oldest + timedelta(days=1)
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM telemetry WHERE ts_utc < %s", (nxt,))
            day_rows = cur.fetchone()[0]
        conn.commit()
        runs = [
            measure(conn, "DELETE (파티션 없음)",
                    f"DELETE FROM telemetry_plain WHERE ts_utc < '{nxt:%Y-%m-%d}'"),
            measure(conn, "DROP PARTITION",
                    f"ALTER TABLE telemetry DROP PARTITION p{oldest:%Y%m%d}"),
        ]

        print(f"\n== 가장 오래된 하루({oldest}) 지우기")
        print(f"{'방법':<20}{'Primary 시간':>12}{'지운 행':>10}{'binlog':>14}   Replica 따라잡기")
        for r in runs:
            rep = ", ".join(f"{k.split('-')[1]} {v:.2f}s" if v is not None else f"{k} 시간초과"
                            for k, v in r["replica"].items())
            # DROP PARTITION은 영향 행 수를 돌려주지 않으므로 미리 센 하루치 행 수를 쓴다
            rows = f"{r['rows']:,}" if r["rows"] and r["rows"] > 0 else f"{day_rows:,}*"
            print(f"{r['label']:<20}{r['seconds']:>11.3f}s{rows:>10}{r['binlog']:>12,} B   {rep}")

        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM telemetry")
            a = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM telemetry_plain")
            b = cur.fetchone()[0]
        conn.commit()
        print("* 지우기 전에 센 그 날의 행 수")
        print(f"\n정리 후 행 수: telemetry {a:,} / telemetry_plain {b:,} → {'같음' if a == b else '다름'}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
