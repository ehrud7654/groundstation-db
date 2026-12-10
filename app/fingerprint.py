"""한 서버의 테이블 내용 해시를 출력한다. 복구용 임시 서버처럼 app.db.NODES에 없는 서버를 검사할 때 쓴다.
check_consistency와 같은 해시(저장 컬럼 CRC32의 BIT_XOR)라 결과를 그대로 비교할 수 있다.

사용법:
  python -m app.fingerprint --port 3314 contact_schedule satellite
  → contact_schedule 199 1234567890
"""
import argparse
import os

import pymysql

from app.check_consistency import content_hash_sql


def fingerprint(port, tables, host="127.0.0.1"):
    conn = pymysql.connect(host=host, port=port, user="root",
                           password=os.getenv("GS_ROOT_PASSWORD", "rootpw"), database="groundstation")
    try:
        with conn.cursor() as cur:
            cur.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT")
            out = {}
            for t in tables:
                cur.execute(content_hash_sql(cur, t))
                n, h = cur.fetchone()
                out[t] = (n, int(h or 0))
            conn.commit()
            return out
    finally:
        conn.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=3311)
    ap.add_argument("tables", nargs="+")
    a = ap.parse_args()
    for t, (n, h) in fingerprint(a.port, a.tables).items():
        print(t, n, h)


if __name__ == "__main__":
    main()
