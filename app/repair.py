"""Replica의 어긋난 행을 찾아(diff) Primary 값으로 고친다(repair).

check_consistency는 "어느 테이블이 다른가"까지만 알려 준다. 이 도구는 기본키 단위로
  - missing : Primary에는 있는데 Replica에 없는 행
  - extra   : Replica에만 있는 행
  - changed : 둘 다 있지만 저장 컬럼 값이 다른 행
을 찾는다. --apply 를 주면 Replica에서 Primary 값으로 맞춘다.

복구 원칙:
  - Primary가 기준이다. Replica에만 있는 행은 지운다.
  - Replica 세션에서 FOREIGN_KEY_CHECKS=0: 같은 테이블 집합을 Primary와 같게 만드는 중이라
    중간 상태의 참조 순서 때문에 실패하지 않게 한다.
  - REPLACE 대신 INSERT ... ON DUPLICATE KEY UPDATE: REPLACE는 지우고 다시 넣어서
    이 행을 참조하는 자식 행(예: contact_schedule → pass)과 충돌할 수 있다.
  - 가상(생성) 컬럼은 비교·복구 대상에서 뺀다.

사용법:
  python -m app.repair --replica replica-jeju                 # 모든 테이블 diff만
  python -m app.repair --replica replica-jeju --table pass --apply
"""
import argparse
import os

from app.db import connect

ROOT = {"user": "root", "password": os.getenv("GS_ROOT_PASSWORD", "rootpw")}


def table_meta(cur, table):
    """(기본키 컬럼들, 저장 컬럼들)."""
    cur.execute(
        "SELECT column_name FROM information_schema.key_column_usage "
        "WHERE table_schema = DATABASE() AND table_name = %s AND constraint_name = 'PRIMARY' "
        "ORDER BY ordinal_position",
        (table,),
    )
    pk = [r[0] for r in cur.fetchall()]
    cur.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = DATABASE() AND table_name = %s AND extra NOT LIKE '%%GENERATED%%' "
        "ORDER BY ordinal_position",
        (table,),
    )
    cols = [r[0] for r in cur.fetchall()]
    return pk, cols


def row_hashes(conn, table, pk, cols):
    """{기본키 튜플: 행 해시}."""
    pk_sql = ", ".join(f"`{c}`" for c in pk)
    body = ", ".join(f"IFNULL(`{c}`, '\\\\N')" for c in cols)
    with conn.cursor() as cur:
        cur.execute(f"SELECT {pk_sql}, MD5(CONCAT_WS('|', {body})) FROM `{table}`")
        return {tuple(r[:-1]): r[-1] for r in cur.fetchall()}


def diff(primary_rows, replica_rows):
    """두 {pk: hash} 비교. 순수 함수. 반환 (missing, extra, changed) — 각 정렬된 pk 목록."""
    p, r = set(primary_rows), set(replica_rows)
    missing = sorted(p - r)
    extra = sorted(r - p)
    changed = sorted(k for k in p & r if primary_rows[k] != replica_rows[k])
    return missing, extra, changed


def apply_fix(pconn, rconn, table, pk, cols, missing, extra, changed):
    where = " AND ".join(f"`{c}` = %s" for c in pk)
    col_sql = ", ".join(f"`{c}`" for c in cols)
    placeholders = ", ".join(["%s"] * len(cols))
    update = ", ".join(f"`{c}` = VALUES(`{c}`)" for c in cols if c not in pk)
    upsert = (f"INSERT INTO `{table}` ({col_sql}) VALUES ({placeholders}) "
              f"ON DUPLICATE KEY UPDATE {update}")
    with pconn.cursor() as pc, rconn.cursor() as rc:
        rc.execute("SET SESSION FOREIGN_KEY_CHECKS = 0")
        for key in missing + changed:
            pc.execute(f"SELECT {col_sql} FROM `{table}` WHERE {where}", key)
            rc.execute(upsert, pc.fetchone())
        for key in extra:
            rc.execute(f"DELETE FROM `{table}` WHERE {where}", key)
        rc.execute("SET SESSION FOREIGN_KEY_CHECKS = 1")
    rconn.commit()
    pconn.commit()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--replica", required=True, choices=["replica-seoul", "replica-jeju"])
    parser.add_argument("--table", help="한 테이블만. 생략하면 전부")
    parser.add_argument("--apply", action="store_true", help="Replica를 Primary 값으로 고친다")
    parser.add_argument("--show", type=int, default=5, help="종류별로 보여 줄 기본키 수")
    parser.add_argument("--wait", type=int, default=30, help="Replica가 따라오기를 기다릴 최대 초")
    args = parser.parse_args()

    pconn = connect("primary", **ROOT)
    rconn = connect(args.replica, **ROOT)
    with rconn.cursor() as cur:
        # Replica도 binlog를 쓰므로(승격 대비, 12/10 (5)) 복구 쓰기는 binlog에 남기지 않는다.
        # 남기면 Primary에 없는 GTID가 Replica에 생겨, 이 Replica가 승격될 때 다른 노드가 엉뚱한 변경을 받는다.
        # 트랜잭션 안에서는 바꿀 수 없으므로(오류 1694) 접속 직후 첫 문장으로 둔다.
        cur.execute("SET SESSION sql_log_bin = 0")
    try:
        with pconn.cursor() as cur:
            if args.table:
                tables = [args.table]
            else:
                cur.execute(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = DATABASE() AND table_type = 'BASE TABLE' ORDER BY table_name"
                )
                tables = [r[0] for r in cur.fetchall()]
        # 아직 복제 중인 변경을 "다르다"고 오판하지 않도록, Replica가 Primary의 현재 위치까지 오기를 기다린다.
        # (Primary에 쓰기가 계속 들어오는 중이면 그 사이 변경은 여전히 다르게 보일 수 있다 → 조용할 때 실행)
        with pconn.cursor() as cur:
            cur.execute("SELECT @@gtid_binlog_pos")
            pos = cur.fetchone()[0]
        with rconn.cursor() as cur:
            cur.execute("SELECT MASTER_GTID_WAIT(%s, %s)", (pos, args.wait))
            if cur.fetchone()[0] != 0:
                print(f"주의: {args.replica}가 {args.wait}초 안에 {pos}까지 오지 못했다 (복제가 멈췄을 수 있음)")
        total = 0
        for table in tables:
            with pconn.cursor() as cur:
                pk, cols = table_meta(cur, table)
            missing, extra, changed = diff(
                row_hashes(pconn, table, pk, cols), row_hashes(rconn, table, pk, cols)
            )
            n = len(missing) + len(extra) + len(changed)
            total += n
            if n == 0:
                print(f"{table:17} 같음")
                continue
            print(f"{table:17} missing {len(missing)}, extra {len(extra)}, changed {len(changed)}  "
                  f"(기본키 {', '.join(pk)})")
            for name, keys in (("missing", missing), ("extra", extra), ("changed", changed)):
                if keys:
                    print(f"  {name}: {keys[:args.show]}{' ...' if len(keys) > args.show else ''}")
            if args.apply:
                apply_fix(pconn, rconn, table, pk, cols, missing, extra, changed)
                print(f"  → {args.replica}에 {n}행 복구")
        print(f"합계: 다른 행 {total}개" + (" (복구함)" if args.apply and total else ""))
    finally:
        pconn.close()
        rconn.close()


if __name__ == "__main__":
    main()
