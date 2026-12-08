"""사이트 간 데이터 정합성 검증.

1) 각 Replica의 복제 스레드 상태와 지연(Seconds_Behind_Master)을 확인한다.
2) 모든 노드에서 테이블별 행 수와 CHECKSUM TABLE 값을 구해 Primary와 비교한다.
불일치가 있으면 종료 코드 1을 돌려준다 (cron·CI에서 알림 조건으로 쓸 수 있다).

사용법:
  python -m app.check_consistency
"""
import os
import sys

from app.db import NODES, connect

TABLES = ["ground_station", "satellite", "tle", "pass"]
ROOT = {"user": "root", "password": os.getenv("GS_ROOT_PASSWORD", "rootpw")}


def replica_status(node):
    conn = connect(node, **ROOT)
    try:
        with conn.cursor() as cur:
            cur.execute("SHOW SLAVE STATUS")
            row = cur.fetchone()
            if row is None:
                return None
            status = dict(zip([d[0] for d in cur.description], row))
            return {
                "io": status["Slave_IO_Running"],
                "sql": status["Slave_SQL_Running"],
                "lag_s": status["Seconds_Behind_Master"],
                "error": status["Last_Error"],
            }
    finally:
        conn.close()


def table_fingerprint(node):
    """{테이블: (행 수, 체크섬)}. 같은 트랜잭션 안에서 읽어 한 시점의 값을 얻는다."""
    conn = connect(node, **ROOT)
    try:
        with conn.cursor() as cur:
            cur.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT")
            result = {}
            for table in TABLES:
                cur.execute(f"SELECT COUNT(*) FROM `{table}`")
                count = cur.fetchone()[0]
                cur.execute(f"CHECKSUM TABLE `{table}`")
                checksum = cur.fetchone()[1]
                result[table] = (count, checksum)
            conn.commit()
            return result
    finally:
        conn.close()


def main():
    ok = True
    replicas = [n for n in NODES if n != "primary"]

    print("== 복제 상태")
    for node in replicas:
        st = replica_status(node)
        healthy = st is not None and st["io"] == "Yes" and st["sql"] == "Yes"
        ok &= healthy
        print(f"{node:15} {'OK ' if healthy else 'BAD'} {st}")

    print("== 테이블 비교 (행 수, 체크섬)")
    base = table_fingerprint("primary")
    others = {n: table_fingerprint(n) for n in replicas}
    for table in TABLES:
        line = f"{table:15} primary={base[table]}"
        for node, fp in others.items():
            same = fp[table] == base[table]
            ok &= same
            line += f" | {node}={fp[table]}{'' if same else ' <-- 불일치'}"
        print(line)

    print("결과:", "일치" if ok else "불일치 발견")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
