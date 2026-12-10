"""성능 개선 실험: 느린 쿼리 찾기 → 실행 계획 확인 → 인덱스 추가 → 같은 쿼리 다시 측정.

순서 (DBA가 실제로 하는 순서를 따른다):
  1) 인덱스 없는 상태로 되돌린다 (다시 실행해도 같은 실험이 되도록)
  2) 슬로 쿼리 로그를 켜고(0.05초 이상, 테이블에 기록) 운영 화면에서 쓸 법한 쿼리 7개를 앱 계정으로 실행
  3) mysql.slow_log에서 느린 쿼리를 모아 본다 — 무엇을 고칠지는 여기서 정한다
  4) 쿼리마다 실행 시간(5회 중앙값), 실제로 읽은 행 수(Handler_read_* 증가분), EXPLAIN을 기록
  5) db/migrations/005_telemetry_indexes.sql 적용 → 4)를 바로 다시 측정, ANALYZE TABLE 뒤에 한 번 더 측정
     (첫 실행에서 인덱스 직후 통계가 아직 없어 옵티마이저가 더 나쁜 계획을 고른 쿼리가 있었다 — W3)
  6) 인덱스의 대가: 인덱스 크기, 쓰기 시간(2만 행 INSERT)을 전·후 비교

사용법:
  python -m app.perf_bench
"""
import os
import statistics
import time
from datetime import datetime, timedelta
from pathlib import Path

from app.db import connect

ROOT = {"user": "root", "password": os.getenv("GS_ROOT_PASSWORD", "rootpw")}
MIGRATION = Path(__file__).resolve().parent.parent / "db" / "migrations" / "005_telemetry_indexes.sql"
NEW_INDEXES = {
    "telemetry": ["ix_telemetry_pass", "ix_telemetry_sat_ts"],
    "telemetry_plain": ["ix_telemetry_plain_pass", "ix_telemetry_plain_sat_ts"],
}

# 운영 화면에서 쓸 법한 쿼리. (이름, SQL) — 값은 데이터에 실제로 있는 것으로 고정했다.
WORKLOAD = [
    ("W1 통과 하나의 텔레메트리 (파티션 없음)",
     "SELECT ts_utc, voltage_v, temp_c, rssi_dbm FROM telemetry_plain WHERE pass_id = 2 ORDER BY ts_utc"),
    ("W2 통과 하나의 텔레메트리 (파티션)",
     "SELECT ts_utc, voltage_v, temp_c, rssi_dbm FROM telemetry WHERE pass_id = 2 ORDER BY ts_utc"),
    ("W3 위성 하나의 최근 6시간 평균 수신 세기",
     "SELECT AVG(rssi_dbm), COUNT(*) FROM telemetry_plain "
     "WHERE norad_id = 22490 AND ts_utc >= '2026-12-11 20:00:00'"),
    ("W4 위성별 마지막 수신 시각",
     "SELECT norad_id, MAX(ts_utc) FROM telemetry_plain GROUP BY norad_id"),
    ("W5 하루 저전압 경보 (7.2V 미만)",
     "SELECT norad_id, station_id, ts_utc, voltage_v FROM telemetry_plain "
     "WHERE ts_utc >= '2026-12-05' AND ts_utc < '2026-12-06' AND voltage_v < 7.2"),
    ("W6 지상국 다음 통과 10개 (대조군: 이미 인덱스 있음)",
     "SELECT pass_id, norad_id, aos_utc, los_utc FROM pass "
     "WHERE station_id = 1 AND aos_utc >= '2026-12-05' ORDER BY aos_utc LIMIT 10"),
    ("W7 지상국 하루 교신 예약 + 위성 이름 (대조군)",
     "SELECT c.schedule_id, s.name, c.start_utc, c.end_utc FROM contact_schedule c "
     "JOIN pass p ON p.pass_id = c.pass_id JOIN satellite s ON s.norad_id = p.norad_id "
     "WHERE c.station_id = 1 AND c.start_utc >= '2026-12-10' AND c.start_utc < '2026-12-11'"),
]


def handler_reads(cur):
    cur.execute("SHOW SESSION STATUS LIKE 'Handler_read%'")
    return sum(int(v) for _, v in cur.fetchall())


def measure(conn, sql, runs=5):
    """(중앙값 ms, 읽은 행 수, EXPLAIN 요약)"""
    with conn.cursor() as cur:
        cur.execute(sql)
        cur.fetchall()  # 한 번 데워 둔다 (버퍼 풀에 올라온 상태에서 비교)
        times = []
        for _ in range(runs):
            t = time.perf_counter()
            cur.execute(sql)
            cur.fetchall()
            times.append((time.perf_counter() - t) * 1000)
        before = handler_reads(cur)
        cur.execute(sql)
        cur.fetchall()
        rows_read = handler_reads(cur) - before - 1  # SHOW STATUS 자체가 읽는 몫을 대략 뺀다
        cur.execute("EXPLAIN " + sql)
        cols = [d[0] for d in cur.description]
        plan = []
        for r in cur.fetchall():
            row = dict(zip(cols, r))
            plan.append(f"{row['table']}:{row['type']}/{row['key'] or '-'}"
                        + (" group-by" if "for group-by" in (row["Extra"] or "") else ""))
    return statistics.median(times), max(rows_read, 0), " ".join(plan)


def index_mb(cur):
    cur.execute("SELECT table_name, ROUND(index_length/1024/1024, 1) FROM information_schema.tables "
                "WHERE table_schema = DATABASE() AND table_name IN ('telemetry', 'telemetry_plain') "
                "ORDER BY table_name")
    return dict(cur.fetchall())


def write_cost(conn, n=20000):
    """telemetry_plain에 n행 INSERT 시간(ms). 미래 시각으로 넣고 바로 지운다."""
    t0 = datetime(2027, 1, 1)
    rows = [(22490, 1, t0 + timedelta(seconds=i), 999999999, 7.40, 10.0, -100.0) for i in range(n)]
    with conn.cursor() as cur:
        t = time.perf_counter()
        cur.executemany("INSERT INTO telemetry_plain VALUES (%s, %s, %s, %s, %s, %s, %s)", rows)
        conn.commit()
        ms = (time.perf_counter() - t) * 1000
        cur.execute("DELETE FROM telemetry_plain WHERE ts_utc >= '2027-01-01'")
        conn.commit()
    return ms


def drop_new_indexes(cur):
    for table, names in NEW_INDEXES.items():
        cur.execute(f"ALTER TABLE {table} " + ", ".join(f"DROP INDEX IF EXISTS {n}" for n in names))


def apply_migration(cur):
    sql = "\n".join(l for l in MIGRATION.read_text(encoding="utf-8").splitlines() if not l.startswith("--"))
    for stmt in filter(str.strip, sql.split(";")):
        if not stmt.strip().upper().startswith("USE"):
            cur.execute(stmt)


def run_workload(label):
    conn = connect("primary")  # 앱 계정
    try:
        return {name: measure(conn, sql) for name, sql in WORKLOAD}
    finally:
        conn.close()


def main():
    admin = connect("primary", **ROOT)
    admin.autocommit(True)
    cur = admin.cursor()

    print("== 1. 인덱스 없는 상태로")
    drop_new_indexes(cur)
    size_before = index_mb(cur)
    write_before = write_cost(admin)

    print("== 2. 슬로 쿼리 로그 켜고 운영 쿼리 실행 (0.05초 이상 기록)")
    cur.execute("SET GLOBAL log_output = 'TABLE'")
    cur.execute("SET GLOBAL long_query_time = 0.05")
    cur.execute("TRUNCATE TABLE mysql.slow_log")
    cur.execute("SET GLOBAL slow_query_log = ON")
    before = run_workload("before")
    cur.execute("SET GLOBAL slow_query_log = OFF")
    cur.execute("SET GLOBAL long_query_time = 10")

    print("== 3. 슬로 쿼리 로그 (느린 순)")
    cur.execute("SELECT COUNT(*), ROUND(AVG(TIME_TO_SEC(query_time))*1000), ROUND(AVG(rows_examined)), "
                "LEFT(REGEXP_REPLACE(sql_text, '\\\\s+', ' '), 90) FROM mysql.slow_log "
                "WHERE db = 'groundstation' GROUP BY sql_text ORDER BY 2 DESC")
    print(f"{'횟수':>4} {'평균ms':>7} {'읽은 행':>10}  쿼리")
    for n, ms, rows, text in cur.fetchall():
        print(f"{n:>4} {ms:>7} {rows:>10,}  {text}")

    print("== 4. 인덱스 추가 (db/migrations/005_telemetry_indexes.sql)")
    t = time.perf_counter()
    apply_migration(cur)
    print(f"인덱스 생성 {time.perf_counter() - t:.1f}초 (두 테이블, 각 {1_427_806:,}행 기준)")
    size_after = index_mb(cur)
    after = run_workload("after")
    cur.execute("ANALYZE TABLE telemetry, telemetry_plain")
    cur.fetchall()
    analyzed = run_workload("analyzed")
    write_after = write_cost(admin)

    print("== 5. 전·후 비교 (시간은 5회 중앙값, 읽은 행 = Handler_read_* 증가분)")
    print("| 쿼리 | 전 ms | 인덱스 직후 ms | ANALYZE 후 ms | 전 읽은 행 | 직후 읽은 행 | ANALYZE 후 읽은 행 | 전 계획 | 직후 계획 | ANALYZE 후 계획 |")
    print("|---|---:|---:|---:|---:|---:|---:|---|---|---|")
    for name, _ in WORKLOAD:
        b, a, z = before[name], after[name], analyzed[name]
        print(f"| {name} | {b[0]:.1f} | {a[0]:.1f} | {z[0]:.1f} | {b[1]:,} | {a[1]:,} | {z[1]:,} "
              f"| {b[2]} | {a[2]} | {z[2]} |")

    print("== 6. 인덱스의 대가")
    for t in size_before:
        print(f"{t:16} 인덱스 크기 {size_before[t]} MB → {size_after[t]} MB")
    print(f"telemetry_plain 2만 행 INSERT {write_before:.0f} ms → {write_after:.0f} ms")
    cur.execute("SET GLOBAL log_output = 'FILE'")
    admin.close()


if __name__ == "__main__":
    main()
