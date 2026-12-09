"""CelesTrak TLE를 받아 위성·TLE·통과 일정을 Primary에 적재한다.

흐름: CelesTrak(텍스트) → TLE 파싱 → satellite/tle upsert
      → 지상국별 통과 계산 → pass upsert → 커밋

여러 번 실행해도 결과가 같도록(idempotent) satellite·tle은 UNIQUE 키 기준
ON DUPLICATE KEY UPDATE로, pass는 시간 겹침 기준 병합(upsert_passes)으로 쓴다.

사용법:
  python -m app.ingest --group resource --hours 48 --limit 20
"""
import argparse
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from skyfield.api import EarthSatellite, load

from app.db import connect
from app.passes import Pass, compute_passes, merge_pass

CELESTRAK_URL = "https://celestrak.org/NORAD/elements/gp.php?GROUP={group}&FORMAT=tle"


def fetch_tle_text(group, cache_dir=None, max_age_hours=2):
    """CelesTrak에서 TLE를 받는다. 받은 원문은 cache_dir에 저장하고, 2시간 안이면 다시 받지 않는다.

    CelesTrak은 같은 자료를 짧은 간격으로 반복해 받지 말라고 안내한다. 재실행 시험이 잦으므로 캐시를 둔다.
    """
    cache = Path(cache_dir) / f"tle_{group}.txt" if cache_dir else None
    if cache and cache.exists() and time.time() - cache.stat().st_mtime < max_age_hours * 3600:
        return cache.read_text(encoding="ascii")
    req = urllib.request.Request(
        CELESTRAK_URL.format(group=group), headers={"User-Agent": "groundstation-db-study"}
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        text = resp.read().decode("ascii")
    if cache:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(text, encoding="ascii")
    return text


def parse_tle(text):
    """3줄(이름, line1, line2) 단위로 자른다. 형식이 깨진 묶음은 건너뛴다."""
    lines = [ln.rstrip() for ln in text.splitlines() if ln.strip()]
    records = []
    for i in range(0, len(lines) - 2, 3):
        name, l1, l2 = lines[i].strip(), lines[i + 1], lines[i + 2]
        if l1.startswith("1 ") and l2.startswith("2 ") and len(l1) == 69 and len(l2) == 69:
            records.append((name, l1, l2))
    return records


def load_tle_from_db(cur, limit):
    """DB에 저장된 위성별 최신 TLE를 (이름, line1, line2)로 돌려준다.

    CelesTrak이 응답하지 않을 때(503 등)나 같은 TLE로 다시 계산해 볼 때 쓴다.
    """
    cur.execute(
        "SELECT s.name, t.line1, t.line2 FROM ("
        "  SELECT norad_id, line1, line2,"
        "         ROW_NUMBER() OVER (PARTITION BY norad_id ORDER BY epoch_utc DESC) AS rn"
        "  FROM tle) t JOIN satellite s USING (norad_id) "
        "WHERE t.rn = 1 ORDER BY s.norad_id LIMIT %s",
        (limit,),
    )
    return [(r[0], r[1], r[2]) for r in cur.fetchall()]


def load_stations(cur):
    cur.execute(
        "SELECT station_id, code, latitude_deg, longitude_deg, altitude_m, min_elevation_deg "
        "FROM ground_station"
    )
    return [
        {"id": r[0], "code": r[1], "lat": float(r[2]), "lon": float(r[3]),
         "alt": float(r[4]), "min_el": float(r[5])}
        for r in cur.fetchall()
    ]


def upsert_satellite_and_tle(cur, sat, line1, line2):
    """EarthSatellite는 TLE 원문을 보관하지 않으므로 파싱한 줄을 따로 받는다."""
    norad_id = sat.model.satnum
    cur.execute(
        "INSERT INTO satellite (norad_id, name) VALUES (%s, %s) "
        "ON DUPLICATE KEY UPDATE name = VALUES(name)",
        (norad_id, sat.name),
    )
    epoch = sat.epoch.utc_datetime().replace(tzinfo=None)
    cur.execute(
        "INSERT INTO tle (norad_id, epoch_utc, line1, line2) VALUES (%s, %s, %s, %s) "
        "ON DUPLICATE KEY UPDATE tle_id = LAST_INSERT_ID(tle_id)",
        (norad_id, epoch, line1, line2),
    )
    return norad_id, cur.lastrowid


def upsert_passes(cur, norad_id, station_id, tle_id, passes):
    """통과를 저장한다. 같은 위성·지상국에서 시간이 겹치는 기록이 있으면 같은 통과로 보고 합친다.

    AOS가 잘린 통과는 실행할 때마다 AOS(=실행 시각)가 달라지므로
    UNIQUE(norad_id, station_id, aos_utc)만으로는 중복을 막을 수 없다.
    그래서 시간 겹침으로 찾고, 찾은 행은 FOR UPDATE로 잠근 뒤 merge_pass 규칙으로 갱신한다.
    """
    for p in passes:
        cur.execute(
            "SELECT pass_id, aos_utc, tca_utc, los_utc, max_elevation_deg, aos_clipped, los_clipped "
            "FROM pass WHERE norad_id = %s AND station_id = %s "
            "AND aos_utc <= %s AND los_utc >= %s ORDER BY aos_utc LIMIT 1 FOR UPDATE",
            (norad_id, station_id, p.los, p.aos),
        )
        row = cur.fetchone()
        if row is None:
            cur.execute(
                "INSERT INTO pass (norad_id, station_id, tle_id, aos_utc, tca_utc, los_utc, "
                "max_elevation_deg, aos_clipped, los_clipped) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (norad_id, station_id, tle_id, p.aos, p.tca, p.los, p.max_elevation_deg,
                 p.aos_clipped, p.los_clipped),
            )
            continue
        existing = Pass(row[1], row[2], row[3], float(row[4]), bool(row[5]), bool(row[6]))
        m = merge_pass(existing, p)
        cur.execute(
            "UPDATE pass SET tle_id = %s, aos_utc = %s, tca_utc = %s, los_utc = %s, "
            "max_elevation_deg = %s, aos_clipped = %s, los_clipped = %s WHERE pass_id = %s",
            (tle_id, m.aos, m.tca, m.los, m.max_elevation_deg, m.aos_clipped, m.los_clipped,
             row[0]),
        )
    return len(passes)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--group", default="resource", help="CelesTrak 그룹 이름")
    parser.add_argument("--hours", type=float, default=48, help="통과 계산 구간(시간)")
    parser.add_argument("--limit", type=int, default=20, help="적재할 위성 수 상한")
    parser.add_argument("--source", choices=["celestrak", "db"], default="celestrak",
                        help="TLE 출처: celestrak(새로 받기) 또는 db(저장된 최신 TLE 재사용)")
    parser.add_argument("--start", help="계산 시작 시각(UTC, 예: 2026-12-10T03:17:00). 기본은 지금")
    parser.add_argument("--cache-dir", default="data", help="TLE 원문 캐시 폴더 (빈 값이면 캐시 안 함)")
    args = parser.parse_args()

    ts = load.timescale()
    if args.source == "db":
        conn = connect("primary")
        try:
            with conn.cursor() as cur:
                records = load_tle_from_db(cur, args.limit)
        finally:
            conn.close()
    else:
        records = parse_tle(fetch_tle_text(args.group, args.cache_dir or None))[: args.limit]
    sats = [EarthSatellite(l1, l2, name, ts) for name, l1, l2 in records]
    if args.start:
        t0 = ts.from_datetime(datetime.fromisoformat(args.start).replace(tzinfo=timezone.utc))
    else:
        t0 = ts.now()
    t1 = ts.tt_jd(t0.tt + args.hours / 24)

    conn = connect("primary")
    try:
        with conn.cursor() as cur:
            stations = load_stations(cur)
            total = 0
            for sat, (_, l1, l2) in zip(sats, records):
                norad_id, tle_id = upsert_satellite_and_tle(cur, sat, l1, l2)
                for st in stations:
                    total += upsert_passes(
                        cur, norad_id, st["id"], tle_id, compute_passes(sat, st, t0, t1, ts)
                    )
        conn.commit()  # 위성 전체를 한 트랜잭션으로: 중간에 실패하면 아무것도 남지 않는다
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    print(f"위성 {len(sats)}기, 지상국 {len(stations)}곳, 통과 {total}건 적재")


if __name__ == "__main__":
    main()
