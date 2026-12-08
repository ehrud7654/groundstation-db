"""DB 접속 설정. 노드 주소는 환경 변수로 바꿀 수 있다."""
import os

import pymysql

NODES = {
    "primary": int(os.getenv("GS_PRIMARY_PORT", "3311")),
    "replica-seoul": int(os.getenv("GS_SEOUL_PORT", "3312")),
    "replica-jeju": int(os.getenv("GS_JEJU_PORT", "3313")),
}
HOST = os.getenv("GS_DB_HOST", "127.0.0.1")
DATABASE = "groundstation"


def connect(node="primary", user=None, password=None):
    """노드 이름으로 접속한다. 쓰기는 primary에만 한다."""
    return pymysql.connect(
        host=HOST,
        port=NODES[node],
        user=user or os.getenv("GS_DB_USER", "gs_app"),
        password=password or os.getenv("GS_DB_PASSWORD", "gs_app_pw"),
        database=DATABASE,
        autocommit=False,
    )
