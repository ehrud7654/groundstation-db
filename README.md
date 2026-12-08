# groundstation-db — 다중 지상국 위성 운영 데이터베이스

공개 위성 궤도 데이터(CelesTrak TLE)로 지상국별 위성 통과 일정을 계산해 MariaDB에 적재하고,
지상국 3곳을 흉내 낸 Primary–Replica 복제 구성에서 **데이터 정합성**을 검증하는 프로젝트.

> 지상국 3곳(대전·서울·제주)은 도시 좌표만 빌린 **가상 사이트**다. 위성·궤도 데이터는 CelesTrak 공개 자료다.

## 구조

```
CelesTrak TLE ──> app/ingest.py ──> [Primary: DJN] ──binlog(GTID)──> [Replica: SEL]
                  (파싱·통과 계산·upsert)        └──────────────────> [Replica: JEJ]
                                                         │
                                  app/check_consistency.py (복제 상태 + 행 수·체크섬 비교)
```

| 경로 | 역할 |
|---|---|
| `db/schema.sql` | ERD를 옮긴 DDL. 지상국·위성·TLE·통과 4개 테이블, 가상 지상국 3곳, 앱 계정 |
| `docker-compose.yml` | MariaDB 11.4 노드 3대 (포트 3311·3312·3313) |
| `scripts/setup_replication.sh` | GTID 복제 구성 후 Primary에 스키마 적용 |
| `app/ingest.py` | TLE 수집 → 위성·TLE·통과 적재 (재실행해도 결과 동일) |
| `app/passes.py` | skyfield 이벤트를 AOS·TCA·LOS 통과로 묶음 |
| `app/check_consistency.py` | 사이트 간 정합성 검증. 불일치 시 종료 코드 1 |

## ERD

```
ground_station 1 ──< pass >── 1 satellite 1 ──< tle
                       └────────── N:1 ──────────┘ (pass.tle_id: 어떤 궤도 요소로 계산했는지)
```

- `pass`의 자연키는 `(norad_id, station_id, aos_utc)` → 같은 통과가 두 번 들어가지 않는다.
- `ix_pass_station_time (station_id, aos_utc)` → "이 지상국의 다음 통과" 조회용.

## 실행

```bash
docker compose up -d
./scripts/setup_replication.sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m app.ingest --group resource --hours 48 --limit 20
.venv/bin/python -m app.check_consistency
.venv/bin/python -m unittest discover -s tests -t .
```

## 설계 선택

- **GTID 복제 + 시작 위치 지정**: 복제 계정은 binlog 없이 만들고, Primary의 현재 GTID 위치부터 복제를 시작한다. 컨테이너 초기화 이벤트를 Replica가 다시 실행하다 충돌하는 것을 막기 위해서다.
- **upsert**: 같은 TLE를 다시 받아도 중복 행이 생기지 않는다. 복제 환경에서 재실행이 안전해야 하기 때문.
- **한 트랜잭션 적재**: 중간에 실패하면 롤백해 Replica에도 반쪽 데이터가 전달되지 않는다.
- **정합성 검증은 스냅샷 안에서**: `START TRANSACTION WITH CONSISTENT SNAPSHOT`으로 행 수와 체크섬을 같은 시점 기준으로 읽는다.

## 진행 현황

- [x] 스키마·복제·적재·정합성 검증 1차 구현, 통과 묶기 단위 테스트
- [ ] 동시성: 두 운영자가 같은 통과를 동시에 예약할 때 이중 예약 막기
- [ ] 장애 재현: Replica 데이터 임의 변경 → 검증 스크립트로 탐지 → 재동기화
- [ ] 백업·복구: mariadb-dump / mariabackup, 복구 시간 측정
- [ ] 성능: 통과 수만 건에서 EXPLAIN 전후 비교
- [ ] MSSQL에 같은 스키마 이식
