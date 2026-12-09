"""사이트 간 데이터 정합성 검증.

1) 각 Replica의 복제 스레드 상태와 지연(Seconds_Behind_Master)을 확인한다.
2) 모든 노드에서 테이블별 행 수와 내용 해시를 구해 Primary와 비교한다.
   내용 해시 = 저장 컬럼(가상 컬럼 제외)을 행마다 이어 붙인 CRC32의 BIT_XOR.
   처음에는 CHECKSUM TABLE을 썼지만, 가상 컬럼(pass.pass_type)이 있는 테이블에서
   데이터가 같아도 노드마다 값이 달라지는 오탐이 나서 바꿨다 (docs/작업기록.md 12/10).
불일치가 있으면 종료 코드 1을 돌려준다 (cron·CI에서 알림 조건으로 쓸 수 있다).

사용법:
  python -m app.check_consistency
"""
import os
import sys

import pymysql

from app.db import NODES, connect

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
                # IO 스레드 오류(예: 1236 binlog 없음)와 SQL 스레드 오류(예: 1032 행 없음)를 모두 본다
                "error": status["Last_IO_Error"] or status["Last_SQL_Error"],
            }
    finally:
        conn.close()


def list_tables():
    """Primary의 groundstation 스키마에 있는 테이블 전부. 새 테이블이 생겨도 자동으로 검사한다."""
    conn = connect("primary", **ROOT)
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = DATABASE() AND table_type = 'BASE TABLE' ORDER BY table_name"
            )
            return [r[0] for r in cur.fetchall()]
    finally:
        conn.close()


def content_hash_sql(cur, table):
    """행 수와 순서에 무관한 내용 해시를 구하는 SQL. 가상(생성) 컬럼은 빼고 저장 컬럼만 쓴다."""
    cur.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = DATABASE() AND table_name = %s AND extra NOT LIKE '%%GENERATED%%' "
        "ORDER BY ordinal_position",
        (table,),
    )
    cols = [f"IFNULL(`{r[0]}`, '\\N')" for r in cur.fetchall()]
    return f"SELECT COUNT(*), BIT_XOR(CRC32(CONCAT_WS('|', {', '.join(cols)}))) FROM `{table}`"


def table_fingerprint(node, tables):
    """{테이블: (행 수, 체크섬)}. 같은 트랜잭션 안에서 읽어 한 시점의 값을 얻는다."""
    conn = connect(node, **ROOT)
    try:
        with conn.cursor() as cur:
            cur.execute("START TRANSACTION WITH CONSISTENT SNAPSHOT")
            result = {}
            for table in tables:
                cur.execute(content_hash_sql(cur, table))
                count, digest = cur.fetchone()
                result[table] = (count, int(digest or 0))
            conn.commit()
            return result
    finally:
        conn.close()


def main():
    ok = True
    replicas = [n for n in NODES if n != "primary"]

    print("== 복제 상태")
    reachable = []
    for node in replicas:
        try:
            st = replica_status(node)
        except pymysql.err.OperationalError as e:
            # 노드가 꺼져 있어도 검사 도구가 죽지 않고 "접속 불가"로 보고해야 한다 (12/10 장애 재현에서 발견)
            ok = False
            print(f"{node:15} DOWN 접속 불가: {e.args[1] if len(e.args) > 1 else e}")
            continue
        reachable.append(node)
        healthy = st is not None and st["io"] == "Yes" and st["sql"] == "Yes"
        ok &= healthy
        print(f"{node:15} {'OK ' if healthy else 'BAD'} {st}")

    print("== 테이블 비교 (행 수, 내용 해시)")
    tables = list_tables()
    base = table_fingerprint("primary", tables)
    others = {n: table_fingerprint(n, tables) for n in reachable}
    for table in tables:
        line = f"{table:17} primary={base[table]}"
        for node, fp in others.items():
            same = fp[table] == base[table]
            ok &= same
            line += f" | {node}={fp[table]}{'' if same else ' <-- 불일치'}"
        print(line)

    print("결과:", "일치" if ok else "불일치 발견")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
