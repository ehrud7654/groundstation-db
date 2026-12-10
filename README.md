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
| `db/schema.sql` | ERD를 옮긴 DDL. 테이블 7개(지상국·위성·TLE·통과·교신 예약·텔레메트리 2), 가상 지상국 3곳, 앱 계정 |
| `db/migrations/` | 이미 만든 DB에 적용하는 변경 (001 잘린 통과 컬럼, 002 중복 통과 정리, 003 교신 스케줄, 004 텔레메트리 파티션, 005 텔레메트리 조회 인덱스) |
| `docker-compose.yml` | MariaDB 11.4 노드 3대 (포트 3311·3312·3313). Replica도 binlog를 써서 승격 가능 |
| `scripts/setup_replication.sh` | GTID 복제 구성 후 Primary에 스키마 적용 |
| `app/ingest.py` | TLE 수집 → 위성·TLE·통과 적재. 통과는 시간 겹침 기준 병합이라 재실행해도 중복 없음 |
| `app/passes.py` | skyfield 이벤트를 AOS·TCA·LOS 통과로 묶음. 계산 구간에 잘린 통과도 보존하고 병합 규칙을 가짐 |
| `docs/작업기록.md` | 날짜별 작업·발견한 문제·검증 수치 |
| `docs/SQL기초.md`, `scripts/study_sandbox.sh` | SQL·DB 입문 트랙 B0~B8과 연습용 DB(`study`) 생성 |
| `docs/학습가이드.md` | 이 프로젝트로 DB·DBA를 처음부터 공부하는 모듈 0~10 (Claude Code에서는 `/study`, `/quiz`) |
| `app/check_consistency.py` | 사이트 간 정합성 검증(모든 테이블의 행 수·내용 해시). 불일치 시 종료 코드 1 |
| `app/schedule.py` | 교신 예약: 우선순위 스케줄러, 지상국 잠금으로 이중 예약 방지 |
| `app/booking_race.py` | 두 세션 동시 예약 경쟁 재현 (잠금·격리수준별 비교) |
| `app/repair.py` | Replica와 Primary를 기본키 단위로 비교(missing/extra/changed), `--apply`로 Primary 값 복구 |
| `scripts/rebuild_replica.sh` | 덤프(GTID 위치 포함)로 Replica 재구축 |
| `scripts/fault_drift.sh`, `scripts/fault_outage.sh` | 장애 재현 ① 데이터 어긋남, ② 사이트 정지·binlog 유실 (로그: `docs/runs/`) |
| `app/telemetry_gen.py` | 통과마다 1초 간격 가상 텔레메트리 생성, 일 단위 파티션 재구성 |
| `scripts/pitr_drill.sh` | 백업·복구 훈련: 실수 DELETE → 논리·물리 백업 + binlog로 사고 직전 복원 → 지워진 행만 운영에 되돌림 |
| `scripts/failover_drill.sh` | 장애 전환 훈련: Primary 강제 종료 → 서울 승격 → 옛 Primary 재합류 거부(1236) → 재구축 → 계획된 전환으로 원복 |
| `app/perf_bench.py` | 슬로 쿼리 로그로 느린 쿼리 찾기 → EXPLAIN → 인덱스 추가 전·후 측정 |
| `app/fingerprint.py` | 임시 복구 서버 등 임의 포트 서버의 테이블 내용 해시 |
| `docs/운영절차서.md` | 상황별 대응 절차 (점검, 어긋남, 재구축, 실수 삭제 복구, 장애 전환, 스키마 변경, 보존) |
| `app/retention_bench.py` | 하루치 삭제: DELETE vs DROP PARTITION (시간·binlog·복제 따라잡기), 파티션 프루닝 EXPLAIN |

## ERD

```mermaid
erDiagram
    ground_station ||--o{ pass : "위를 지나감"
    satellite      ||--o{ pass : "지나감"
    satellite      ||--o{ tle  : "궤도 요소"
    tle            ||--o{ pass : "계산 근거"
    pass           ||--o| contact_schedule : "예약 (통과당 최대 1건)"
    ground_station ||--o{ contact_schedule : "안테나 사용"

    ground_station {
        SMALLINT station_id PK
        CHAR code UK "DJN SEL JEJ"
        DECIMAL latitude_deg "CHECK -90~90"
        DECIMAL longitude_deg "CHECK -180~180"
        DECIMAL min_elevation_deg
        SMALLINT setup_margin_s "안테나 전환 여유"
    }
    satellite {
        INT norad_id PK
        VARCHAR name
        TINYINT priority "0이 가장 높음"
    }
    tle {
        BIGINT tle_id PK
        INT norad_id FK "UK(norad_id, epoch_utc)"
        DATETIME epoch_utc
        CHAR line1
        CHAR line2
    }
    pass {
        BIGINT pass_id PK
        INT norad_id FK "UK(norad_id, station_id, aos_utc)"
        SMALLINT station_id FK
        BIGINT tle_id FK
        DATETIME aos_utc "CHECK aos <= tca <= los"
        DATETIME tca_utc
        DATETIME los_utc
        DECIMAL max_elevation_deg
        BOOLEAN aos_clipped
        BOOLEAN los_clipped
        VARCHAR pass_type "가상 컬럼"
    }
    contact_schedule {
        BIGINT schedule_id PK
        BIGINT pass_id FK,UK
        SMALLINT station_id FK
        DATETIME start_utc "CHECK start < end"
        DATETIME end_utc
        TINYINT priority
        ENUM status "PLANNED DONE FAILED CANCELLED"
    }
    telemetry {
        INT norad_id PK
        SMALLINT station_id PK
        DATETIME ts_utc PK "일 단위 RANGE 파티션 키"
        BIGINT pass_id "FK 없음 (파티션 테이블)"
        DECIMAL voltage_v
        DECIMAL temp_c
        DECIMAL rssi_dbm
    }
```

`telemetry_plain`은 `telemetry`와 같은 구조에 파티션만 없는 비교 실험용 테이블이다. 파티션 테이블은 외래키를 가질 수 없어서 `telemetry.pass_id`는 관계를 코드로만 지킨다(`db/migrations/004_telemetry.sql`).

| 인덱스 | 쓰는 쿼리 |
|---|---|
| `pass.ix_pass_station_time (station_id, aos_utc)` | 지상국의 다음 통과 |
| `pass.ix_pass_overlap (norad_id, station_id, los_utc)` | 같은 통과인지 시간 겹침으로 찾기 (적재) |
| `contact_schedule.ix_schedule_station_time (station_id, start_utc, end_utc)` | 지상국 예약 겹침 확인 (예약) |
| `telemetry*.ix_*_ts (ts_utc)` | 하루 범위 조회 |
| `telemetry*.ix_*_pass (pass_id, ts_utc)` | 통과 하나의 텔레메트리 — 12/10 추가, 312 ms → 3 ms |
| `telemetry*.ix_*_sat_ts (norad_id, ts_utc)` | 위성별 마지막 수신 — 12/10 추가, 271 ms → 0.3 ms |

- `pass`의 `UNIQUE (norad_id, station_id, aos_utc)`는 마지막 방어선이다. AOS는 계산할 때마다 1초 안팎 흔들릴 수 있어서, 같은 통과인지는 **같은 위성·지상국에서 시간이 겹치는지**로 판단한다(`app/ingest.py` `upsert_passes`).
- `ix_pass_overlap (norad_id, station_id, los_utc)` → 그 겹침 조회용.
- `aos_clipped`·`los_clipped` → 계산 구간 경계에 걸려 잘린 통과. `pass_type`(FULL / PARTIAL_START / PARTIAL_END / PARTIAL_BOTH)은 두 값에서 계산되는 가상 컬럼.
- `ix_pass_station_time (station_id, aos_utc)` → "이 지상국의 다음 통과" 조회용.

## 실행

```bash
docker compose up -d
./scripts/setup_replication.sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m app.ingest --group resource --hours 48 --limit 20
# CelesTrak이 응답하지 않으면 DB에 저장된 최신 TLE로 다시 계산
.venv/bin/python -m app.ingest --source db --hours 48
# 계산 시작 시각을 정해 잘린 통과 시나리오 재현 (UTC)
.venv/bin/python -m app.ingest --source db --start 2026-12-12T01:38:00 --hours 1
.venv/bin/python -m app.schedule --from 2026-12-10T00:00:00 --hours 48   # 교신 예약
.venv/bin/python -m app.booking_race --trials 3                           # 동시 예약 경쟁 재현
.venv/bin/python -m app.telemetry_gen --reset                            # 가상 텔레메트리 (관리자 계정)
.venv/bin/python -m app.retention_bench                                   # DELETE vs DROP PARTITION
.venv/bin/python -m app.check_consistency
./scripts/fault_drift.sh                                                  # 장애 재현 ①
./scripts/fault_outage.sh                                                 # 장애 재현 ②
./scripts/pitr_drill.sh                                                   # 실수 DELETE → 시점 복구
./scripts/failover_drill.sh                                               # Primary 장애 → 서울 승격 → 원복
.venv/bin/python -m app.perf_bench                                        # 슬로 쿼리 → 인덱스 전·후
.venv/bin/python -m unittest discover -s tests -t .
```

## 설계 선택

- **GTID 복제 + 시작 위치 지정**: 복제 계정은 binlog 없이 만들고, Primary의 현재 GTID 위치부터 복제를 시작한다. 컨테이너 초기화 이벤트를 Replica가 다시 실행하다 충돌하는 것을 막기 위해서다.
- **upsert → 시간 겹침 병합 (12/10 변경)**: 처음에는 `ON DUPLICATE KEY UPDATE`로 재실행 안전성을 확보했다고 생각했지만, 실제로는 같은 TLE로도 AOS가 ±1초 달라져 454건 중 20건(4.4%)이 중복으로 쌓였다. 이제는 겹치는 통과를 `SELECT ... FOR UPDATE`로 잠그고 병합한다. 기존 중복은 `002` 마이그레이션으로 정리했다.
- **잘린 통과(partial pass) 보존 (12/10 변경)**: 계산 구간 시작에 이미 떠 있거나 끝까지 지지 않은 통과를 버리지 않고 `aos_clipped`·`los_clipped`로 표시해 저장한다. 다음 실행에서 온전히 계산되면 FULL로 승격된다. 병합 규칙은 "잘리지 않은 쪽의 값이 더 정확하다" — 특히 잘린 계산의 최고점(TCA·최대 앙각)은 구간 경계일 수 있어 믿지 않는다. 위성 지상국 현직자의 트러블슈팅 글(통과가 항상 지평선에서 시작한다는 가정 때문에 Partial 패스에서 업링크가 켜지지 않던 버그)을 읽고, 이 코드도 같은 가정을 하고 있음을 발견해 바꿨다.
- **복구는 옆 서버에서, 운영에는 필요한 행만 (12/10)**: 실수 DELETE를 운영 서버째 백업 시점으로 되돌리면 사고 뒤의 정상 변경까지 사라지고 Replica도 다시 만들어야 한다. 임시 서버에 백업 + binlog를 사고 직전까지 재생하고, 지워진 행만 운영에 되돌린다. 운영 쓰기는 멈추지 않고 Replica에는 복제로 전파된다.
- **Replica도 binlog를 쓴다 (12/10)**: 승격되면 남은 Replica가 새 Primary의 binlog에서 이어 받아야 하므로 Replica에도 `log-bin`·`log-slave-updates`와 복제 계정을 둔다. 대신 Replica에 직접 쓰는 복구 작업(`repair.py`, 재구축)은 `sql_log_bin=0`으로 해서 Primary에 없는 GTID가 생기지 않게 한다.
- **적재 계정에 DELETE 권한 없음**: 적재는 INSERT·UPDATE만 한다. 데이터 정리는 마이그레이션으로, 관리자 계정이 명시적으로 실행한다.
- **TLE 출처 선택·캐시**: CelesTrak 503·시간 초과를 겪었다. `--source db`로 저장된 TLE를 재사용하고, 받은 원문은 `data/`에 2시간 캐시한다.
- **교신 예약은 지상국 행 잠금으로 직렬화 (12/10)**: 시간이 겹치는 다른 통과는 UNIQUE로 막을 수 없어 `ground_station` 행을 `FOR UPDATE`로 잠근 뒤 겹침을 확인한다. 잠금 전에 일반 SELECT를 하면 REPEATABLE READ 스냅샷 때문에 잠가도 이중 예약이 난다는 것을 `booking_race`로 재현했다(3/3 발생 → 규칙 적용 후 0/3).
- **정합성 비교는 내용 해시로 (12/10)**: 가상 컬럼이 있는 테이블에서 `CHECKSUM TABLE`이 데이터가 같아도 노드마다 달라지는 오탐을 냈다. 저장 컬럼의 CRC32 BIT_XOR로 바꾸고, Replica 행을 일부러 바꿔 탐지되는지 음성 시험했다.
- **텔레메트리는 일 단위 파티션, 보존 정리는 DROP PARTITION (12/10)**: 하루치(69,370행) 삭제에서 DELETE는 ROW binlog 2,020,079 B를 만들고 Replica가 0.19~0.25초 뒤 따라왔지만, DROP PARTITION은 164 B·0.02초였다(3회 같은 경향). 하루치 조회는 파티션 1개만 읽어 22.4 ms vs 42.9 ms. 대가로 외래키를 못 쓰고, 모든 PK·UNIQUE에 `ts_utc`가 들어가야 하며, 다음 날 파티션을 미리 만들어 두는 운영 작업이 생긴다.
- **장애 대응 도구는 장애 중에도 동작해야 (12/10)**: 노드가 꺼지면 검사 도구가 트레이스백으로 죽던 것을 `DOWN`으로 보고하도록 고쳤다. Replica 어긋남은 오류 이벤트를 건너뛰지 않고 행 단위로 Primary 값에 맞춘 뒤 복제를 재시작한다. binlog가 이미 사라졌으면 덤프로 재구축한다.
- **한 트랜잭션 적재**: 중간에 실패하면 롤백해 Replica에도 반쪽 데이터가 전달되지 않는다.
- **정합성 검증은 스냅샷 안에서**: `START TRANSACTION WITH CONSISTENT SNAPSHOT`으로 행 수와 내용 해시를 같은 시점 기준으로 읽는다.

## 진행 현황

- [x] 스키마·복제·적재·정합성 검증 1차 구현, 통과 묶기 단위 테스트
- [x] 잘린 통과 보존·병합, 중복 통과 원인 분석·정리 (실제 DB 시나리오 확인) — `docs/작업기록.md` 12/10
- [x] 동시성: 교신 스케줄·우선순위 배정, 동시 예약 경쟁 재현과 해결 — `docs/작업기록.md` 12/10 (2)
- [x] 장애 재현 ①: Replica 어긋남 탐지·행 단위 복구, 어긋남으로 인한 복제 정지(1032) 복구 — `docs/작업기록.md` 12/10 (4)
- [x] 장애 재현 ②: 사이트 정지 중 적재 후 따라잡기, binlog 유실(1236) → 덤프 재구축
- [x] 텔레메트리 시간 파티셔닝과 보존 정리 실험 — `docs/작업기록.md` 12/10 (3)
- [x] 백업·복구: 논리·물리 백업 + binlog 시점 복구(PITR), 복구 시간 측정 — `docs/작업기록.md` 12/10 (5)
- [x] 장애 전환: Primary 장애 → Replica 승격, 잃은 트랜잭션 처리, 계획된 전환 — 12/10 (5)
- [x] 성능: 텔레메트리 143만 행에서 슬로 쿼리 로그 → 인덱스 → 전·후 비교 — 12/10 (5)
- [x] ERD(README), 운영 절차서(`docs/운영절차서.md`)
- [ ] MSSQL에 같은 스키마 이식
