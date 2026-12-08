"""CelesTrak TLE를 받아 위성·TLE·통과 일정을 Primary에 적재한다.

흐름: CelesTrak(텍스트) → TLE 파싱 → satellite/tle upsert
      → 지상국별 통과 계산 → pass upsert → 커밋

여러 번 실행해도 결과가 같도록(idempotent) 모든 INSERT는
UNIQUE 키 기준 ON DUPLICATE KEY UPDATE로 쓴다.

사용법:
  python -m app.ingest --group resource --hours 48 --limit 20
"""
import argparse
import urllib.request

from skyfield.api import EarthSatellite, load

from app.db import connect
from app.passes import compute_passes

CELESTRAK_URL = "https://celestrak.org/NORAD/elements/gp.php?GROUP={group}&FORMAT=tle"


def fetch_tle_text(group):
    req = urllib.request.Request(
        CELESTRAK_URL.format(group=group), headers={"User-Agent": "groundstation-db-study"}
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("ascii")


def parse_tle(text):
    """3줄(이름, line1, line2) 단위로 자른다. 형식이 깨진 묶음은 건너뛴다."""
    lines = [ln.rstrip() for ln in text.splitlines() if ln.strip()]
    records = []
    for i in range(0, len(lines) - 2, 3):
        name, l1, l2 = lines[i].strip(), lines[i + 1], lines[i + 2]
        if l1.startswith("1 ") and l2.startswith("2 ") and len(l1) == 69 and len(l2) == 69:
            records.append((name, l1, l2))
    return records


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
    rows = [
        (norad_id, station_id, tle_id, p.aos, p.tca, p.los, p.max_elevation_deg)
        for p in passes
    ]
    if rows:
        cur.executemany(
            "INSERT INTO pass (norad_id, station_id, tle_id, aos_utc, tca_utc, los_utc, "
            "max_elevation_deg) VALUES (%s, %s, %s, %s, %s, %s, %s) "
            "ON DUPLICATE KEY UPDATE tle_id = VALUES(tle_id), tca_utc = VALUES(tca_utc), "
            "los_utc = VALUES(los_utc), max_elevation_deg = VALUES(max_elevation_deg)",
            rows,
        )
    return len(rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--group", default="resource", help="CelesTrak 그룹 이름")
    parser.add_argument("--hours", type=int, default=48, help="통과 계산 구간(시간)")
    parser.add_argument("--limit", type=int, default=20, help="적재할 위성 수 상한")
    args = parser.parse_args()

    ts = load.timescale()
    records = parse_tle(fetch_tle_text(args.group))[: args.limit]
    sats = [EarthSatellite(l1, l2, name, ts) for name, l1, l2 in records]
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
