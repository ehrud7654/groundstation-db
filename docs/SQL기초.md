# SQL·DB 기초 트랙 (프로젝트 들어가기 전)

**DB가 뭔지, MariaDB가 뭔지부터** 시작한다. 예제는 전부 이 프로젝트의 실제 데이터(위성·지상국·통과)로 한다.
그래서 기초를 마치면 프로젝트 코드에 나오는 SQL이 이미 눈에 익어 있다.

- 9개 레슨, 하루 2~3개씩 약 3~4일(레슨당 30~60분).
- 끝나면 `docs/학습가이드.md` 모듈 0으로 넘어간다.
- Claude Code에서는 `/study`가 이 트랙부터 진행한다. 모르는 SQL을 만나면 `/sql <SQL 문장>`으로 한 줄씩 풀이를 받는다.

## 연습 환경

```bash
./scripts/study_sandbox.sh                                   # 연습 DB(study) 만들기. 다시 실행하면 초기화
docker exec -it gs-primary mariadb -uroot -prootpw study     # 연습 DB에 들어가기 (나올 때: exit)
```

- `study`는 프로젝트 DB(`groundstation`)에서 위성 20기·지상국 3곳·**2026-12-10 하루치 통과 217건**을 복사한 연습장이다. 마음껏 지우고 고쳐도 된다.
- 들어가면 프롬프트가 `MariaDB [study]>`로 바뀐다. SQL은 **세미콜론(`;`)으로 끝나야** 실행된다.
- 셸에서 `docker`를 못 찾으면 먼저: `export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"`

| 레슨 | 주제 | 배우는 SQL |
|---|---|---|
| B0 | DB와 MariaDB가 뭔가, 이 프로젝트는 뭘 하나 | (SQL 없음) `SELECT VERSION()` |
| B1 | 테이블 구경하기 | `SHOW`, `DESCRIBE`, `SELECT *`, `LIMIT`, 자료형 |
| B2 | 원하는 행만 골라 보기 | `WHERE`, `AND/OR`, `BETWEEN`, `LIKE`, `IN`, `ORDER BY` |
| B3 | 세고 묶기 | `COUNT`, `AVG`, `SUM`, `GROUP BY`, `HAVING` |
| B4 | 테이블 합치기 | `JOIN`, `LEFT JOIN`, 별칭 |
| B5 | 바꾸기와 트랜잭션 | `INSERT`, `UPDATE`, `DELETE`, `START TRANSACTION`, `COMMIT`, `ROLLBACK` |
| B6 | 키·제약·인덱스 | `PRIMARY KEY`, `FOREIGN KEY`, `UNIQUE`, `CHECK`, `INDEX`, `EXPLAIN` |
| B7 | 한 단계 더 | 서브쿼리, 날짜 계산, `ROW_NUMBER()` |
| B8 | 서버가 여러 대일 때 맛보기 | 복제 확인 |

---

## B0. DB와 MariaDB가 뭔가

**DB(데이터베이스)** = 데이터를 정해진 모양으로 모아 둔 곳. 엑셀 파일 하나를 떠올리면 된다.

| 엑셀 | DB |
|---|---|
| 파일 | 데이터베이스 (`study`, `groundstation`) |
| 시트 | 테이블 (`satellite`, `pass` …) |
| 열 머리글 | 컬럼(열) — 이름과 **자료형**이 정해져 있다 |
| 한 줄 | 행(row, 레코드) |

엑셀과 다른 점이 중요하다:
- 여러 사람·프로그램이 **동시에** 읽고 써도 데이터가 꼬이지 않게 관리해 준다 (B5, 프로젝트 모듈 6)
- "이 칸엔 숫자만", "이 값은 다른 표에 있어야 함" 같은 **규칙을 DB가 직접 지킨다** (B6)
- 수백만 줄에서도 원하는 줄을 빨리 찾는다 (B6 인덱스)
- 서버가 꺼져도, 중간에 실패해도 데이터가 망가지지 않게 한다

**DBMS** = 이런 DB를 관리하는 프로그램. **MariaDB**는 그중 하나로, MySQL에서 갈라져 나온 무료(오픈소스) 관계형 DBMS다. 같은 종류로 MySQL, PostgreSQL, Oracle, MS SQL Server(MSSQL)가 있다. **SQL**은 이 DBMS들에게 일을 시키는 공통 언어다(제품마다 사투리가 조금 있다).

**서버와 클라이언트:** MariaDB는 계속 켜져서 요청을 기다리는 **서버** 프로그램이다. 우리가 `mariadb` 명령으로 접속하거나, 파이썬 코드(`app/db.py`)가 접속하는 쪽이 **클라이언트**다.

**Docker 컨테이너:** 이 프로젝트는 내 Mac에 MariaDB를 직접 설치하지 않고, Docker로 "MariaDB가 설치된 작은 가상 컴퓨터" 3개를 띄웠다 (`docker-compose.yml`). `gs-primary`(대전), `gs-replica-seoul`(서울), `gs-replica-jeju`(제주).

**이 프로젝트를 한 문단으로:** 인공위성은 지구를 돌며 하루에 몇 번씩 지상국 하늘을 지나간다. 지나가는 몇 분 동안만 지상국과 통신할 수 있다. 이 프로젝트는 공개된 궤도 정보로 "어느 위성이 언제 어느 지상국 위를 지나가는지(통과, pass)"를 계산해 DB에 저장한다. 그다음 그 통과 중 어느 것을 실제로 쓸지 예약하고, 위성이 보낸 상태값(텔레메트리)을 쌓는다. 지상국 3곳의 DB 서버가 늘 같은 데이터를 갖도록 관리한다. DBA가 하는 일 — **데이터가 틀리지 않게, 잃어버리지 않게, 빨리 꺼낼 수 있게** — 을 작게 흉내 낸 것이다.

**해 보기**
```sql
SELECT VERSION();      -- MariaDB 버전
SHOW DATABASES;        -- 이 서버에 있는 데이터베이스(파일) 목록
SELECT NOW();          -- 서버의 지금 시각 (UTC)
```

**스스로 답해 보기**
1. 엑셀로도 표를 관리할 수 있는데 왜 DB를 쓰나? 두 가지 이상.
2. MariaDB, SQL, Docker는 각각 무엇인가? 한 줄씩.

---

## B1. 테이블 구경하기

```sql
SHOW TABLES;                 -- 이 DB의 테이블 목록
DESCRIBE satellite;          -- 컬럼 이름, 자료형, 빈 값 허용 여부, 키
SELECT * FROM satellite;     -- 전부 보기 (* = 모든 컬럼)
SELECT * FROM pass LIMIT 5;  -- 앞의 5줄만
```

**자료형**(컬럼에 넣을 수 있는 값의 종류)

| 자료형 | 뜻 | 이 프로젝트 예 |
|---|---|---|
| `INT`, `BIGINT`, `SMALLINT` | 정수 (크기만 다름). `UNSIGNED` = 음수 없음 | `norad_id` (위성 번호), `pass_id` |
| `DECIMAL(4,1)` | 정확한 소수. 전체 4자리 중 소수점 아래 1자리 → 최대 999.9 | `max_elevation_deg` (최대 고도각) |
| `VARCHAR(100)` | 최대 100자 문자열 | `name` (위성 이름) |
| `DATETIME` | 날짜+시각 | `aos_utc` (통과 시작 시각) |

`NULL` = "값이 없음". `NOT NULL`이 붙은 컬럼은 반드시 값이 있어야 한다.

**테이블 4개의 의미** (`study` 기준)
- `ground_station`: 지상국 3곳 (코드 DJN·SEL·JEJ, 위도·경도)
- `satellite`: 위성 20기 (`norad_id`가 위성마다 다른 번호)
- `pass`: 통과 한 번 = 한 줄. 어느 위성(`norad_id`)이 어느 지상국(`station_id`) 위를 언제 지나가나. AOS(보이기 시작) · TCA(가장 높이) · LOS(사라짐)
- `memo`: 연습용 빈 테이블

**연습**
1. `pass` 테이블에는 컬럼이 몇 개 있나?
2. 위성 이름이 들어 있는 컬럼의 최대 글자 수는?

<details><summary>답</summary>

1. `DESCRIBE pass;` → 7개 (pass_id, norad_id, station_id, aos_utc, tca_utc, los_utc, max_elevation_deg)
2. `DESCRIBE satellite;` → `name varchar(100)` → 100자
</details>

---

## B2. 원하는 행만 골라 보기

```sql
SELECT name, norad_id FROM satellite ORDER BY name LIMIT 5;      -- 필요한 컬럼만, 이름순 5개

SELECT pass_id, aos_utc, max_elevation_deg
FROM pass
WHERE max_elevation_deg >= 60              -- 조건: 고도각 60도 이상 (머리 위 가까이 지나감)
ORDER BY max_elevation_deg DESC;           -- 높은 순 (DESC = 내림차순, ASC = 오름차순)

SELECT * FROM pass WHERE station_id = 1 AND max_elevation_deg > 70;          -- 대전 AND 70도 초과
SELECT * FROM pass WHERE aos_utc BETWEEN '2026-12-10 12:00:00' AND '2026-12-10 13:00:00';
SELECT name FROM satellite WHERE name LIKE '%KOMPSAT%';         -- 이름에 KOMPSAT이 들어간 위성
SELECT * FROM satellite WHERE norad_id IN (22490, 25504);       -- 목록 중 하나
```

- **SQL을 읽는 순서**: `FROM`(어느 표에서) → `WHERE`(어떤 줄을) → `SELECT`(어떤 칸을) → `ORDER BY`(어떤 순서로) → `LIMIT`(몇 줄)
- 문자열·날짜는 작은따옴표 `'...'`로 감싼다
- `LIKE`의 `%` = 아무 글자 0개 이상

**연습**
1. 제주(`station_id = 3`) 통과 중 고도각이 가장 높은 3개의 `pass_id`와 고도각
2. 2026-12-10 오전(00:00~12:00 UTC)에 시작한 통과는 몇 개? (B3의 COUNT를 미리 써도 됨)
3. 이름이 `COSMO`로 시작하는 위성

<details><summary>답</summary>

```sql
SELECT pass_id, max_elevation_deg FROM pass WHERE station_id = 3 ORDER BY max_elevation_deg DESC LIMIT 3;
SELECT COUNT(*) FROM pass WHERE aos_utc >= '2026-12-10 00:00:00' AND aos_utc < '2026-12-10 12:00:00';
SELECT * FROM satellite WHERE name LIKE 'COSMO%';
```
2번: 끝을 `<`로 잡으면 12:00:00 정각이 두 구간에 겹쳐 들어가지 않는다. 시간 범위는 보통 "이상 ~ 미만"으로 쓴다 — 프로젝트 코드도 그렇다.
</details>

---

## B3. 세고 묶기

```sql
SELECT COUNT(*) FROM pass;                                  -- 전체 몇 줄
SELECT COUNT(*) FROM pass WHERE station_id = 1;             -- 대전 통과 수
SELECT MAX(max_elevation_deg), MIN(max_elevation_deg), AVG(max_elevation_deg) FROM pass;

-- 지상국별로 묶어서 세기
SELECT station_id, COUNT(*) AS passes, ROUND(AVG(max_elevation_deg), 1) AS avg_el
FROM pass
GROUP BY station_id;

-- 위성별 통과 수 중 12번 이상인 위성만
SELECT norad_id, COUNT(*) AS n
FROM pass
GROUP BY norad_id
HAVING COUNT(*) >= 12
ORDER BY n DESC;
```

- `GROUP BY` = 같은 값끼리 묶어 묶음마다 한 줄로 요약. 엑셀 피벗 테이블과 같은 생각
- `AS` = 결과 컬럼에 별명
- **WHERE vs HAVING**: `WHERE`는 묶기 **전** 줄을 거르고, `HAVING`은 묶은 **뒤** 묶음을 거른다
- 순서: `FROM → WHERE → GROUP BY → HAVING → SELECT → ORDER BY → LIMIT`

**연습**
1. 지상국별 통과 수와 가장 높은 고도각
2. 고도각 30도 이상인 통과만 놓고, 지상국별 개수
3. 통과가 10번 이하인 위성의 `norad_id`

<details><summary>답</summary>

```sql
SELECT station_id, COUNT(*), MAX(max_elevation_deg) FROM pass GROUP BY station_id;
SELECT station_id, COUNT(*) FROM pass WHERE max_elevation_deg >= 30 GROUP BY station_id;
SELECT norad_id, COUNT(*) FROM pass GROUP BY norad_id HAVING COUNT(*) <= 10;
```
2번은 묶기 전 줄을 거르는 것이라 `WHERE`. 3번은 묶은 결과(개수)로 거르는 것이라 `HAVING`.
</details>

---

## B4. 테이블 합치기 (JOIN)

`pass`에는 위성 **번호**만 있고 **이름**은 `satellite`에 있다(같은 정보를 두 번 적지 않으려고 — "정규화"). 이름과 함께 보려면 두 표를 **이어 붙인다.**

```sql
SELECT p.pass_id, s.name, g.code, p.aos_utc
FROM pass p                                             -- p = pass의 별칭
JOIN satellite s      ON p.norad_id   = s.norad_id      -- 위성 번호가 같은 줄끼리 연결
JOIN ground_station g ON p.station_id = g.station_id    -- 지상국 번호가 같은 줄끼리 연결
ORDER BY p.aos_utc
LIMIT 5;

-- 지상국별 하루 총 교신 가능 시간
SELECT g.code, SEC_TO_TIME(SUM(TIMESTAMPDIFF(SECOND, p.aos_utc, p.los_utc))) AS total
FROM pass p JOIN ground_station g ON p.station_id = g.station_id
GROUP BY g.code;
```

- `JOIN`(= INNER JOIN): 양쪽에 짝이 있는 줄만
- `LEFT JOIN`: 왼쪽 표의 줄은 짝이 없어도 전부 남기고, 오른쪽 칸은 `NULL`

```sql
-- 위성마다 통과 수 (통과가 0번인 위성도 보이게)
SELECT s.name, COUNT(p.pass_id) AS n
FROM satellite s LEFT JOIN pass p ON p.norad_id = s.norad_id
GROUP BY s.name
ORDER BY n;
```

**프로젝트에서 나오는 곳:** `app/schedule.py`의 `candidate_passes()` — "아직 예약 안 된 통과"를 `LEFT JOIN contact_schedule ... WHERE c.schedule_id IS NULL`로 찾는다. 짝(예약)이 없는 통과 = 예약 안 된 통과.

**연습**
1. 고도각 80도 이상 통과의 위성 이름·지상국 코드·시작 시각
2. 지상국 코드별 통과 수 (숫자 `station_id` 대신 `DJN` 같은 코드로)

<details><summary>답</summary>

```sql
SELECT s.name, g.code, p.aos_utc FROM pass p
JOIN satellite s ON p.norad_id = s.norad_id JOIN ground_station g ON p.station_id = g.station_id
WHERE p.max_elevation_deg >= 80;

SELECT g.code, COUNT(*) FROM pass p JOIN ground_station g ON p.station_id = g.station_id GROUP BY g.code;
```
</details>

---

## B5. 바꾸기와 트랜잭션

```sql
INSERT INTO memo (title, body) VALUES ('첫 메모', 'INSERT 연습');   -- 한 줄 넣기
SELECT * FROM memo;                                                 -- memo_id는 자동으로 1
UPDATE memo SET body = '고쳤다' WHERE memo_id = 1;                  -- 고치기
DELETE FROM memo WHERE memo_id = 1;                                 -- 지우기
```

> **가장 흔한 사고:** `UPDATE`·`DELETE`에서 `WHERE`를 빼먹으면 **모든 줄**이 바뀐다/지워진다. 실행 전에 같은 `WHERE`로 `SELECT`부터 해 보는 습관.

**트랜잭션** = 여러 작업을 "전부 되거나, 전부 안 되거나" 한 덩어리로 묶는 것. 은행 이체(내 통장 -1만 원, 상대 +1만 원)가 반만 되면 안 되는 것과 같다.

```sql
START TRANSACTION;
DELETE FROM pass;            -- 217줄 전부 지움 (일부러!)
SELECT COUNT(*) FROM pass;   -- 0
ROLLBACK;                    -- 없던 일로
SELECT COUNT(*) FROM pass;   -- 217, 돌아왔다
```
`ROLLBACK` 대신 `COMMIT`이면 확정. 확정 전에는 다른 접속에서 이 변경이 보이지 않는다.

**프로젝트에서 나오는 곳:** `app/ingest.py:175` — 위성 20기의 계산 결과를 한 트랜잭션으로 넣고, 중간에 오류가 나면 `rollback()`(177줄). 실제로 첫 적재 때 코드 오류가 났지만 반쪽 데이터가 남지 않았다(`docs/작업기록.md` 12/08).

**연습**
1. `memo`에 두 줄 넣고, 제목이 '둘째'인 줄만 지우기
2. 트랜잭션 안에서 대전(`station_id=1`) 통과를 모두 지우고, 지상국별 개수를 확인한 뒤 되돌리기

<details><summary>답</summary>

```sql
INSERT INTO memo (title) VALUES ('첫째'), ('둘째');
SELECT * FROM memo WHERE title = '둘째';    -- 먼저 확인
DELETE FROM memo WHERE title = '둘째';

START TRANSACTION;
DELETE FROM pass WHERE station_id = 1;
SELECT station_id, COUNT(*) FROM pass GROUP BY station_id;   -- 1번이 없다
ROLLBACK;
```
</details>

---

## B6. 키·제약·인덱스

**제약** = DB가 스스로 지키는 규칙. 코드가 실수해도 DB가 막는다.

| 제약 | 뜻 | `study.pass`에서 |
|---|---|---|
| `PRIMARY KEY` (PK) | 줄마다 다른 값, 빈 값 불가. 줄의 "주민번호" | `pass_id` |
| `FOREIGN KEY` (FK) | 다른 표에 실제로 있는 값만 | `norad_id`는 `satellite`에 있어야 |
| `UNIQUE` | 중복 금지 (PK와 달리 여러 개 둘 수 있음) | 프로젝트 `pass`의 `(norad_id, station_id, aos_utc)` |
| `NOT NULL` | 빈 값 금지 | 거의 모든 컬럼 |
| `CHECK` | 값 규칙 | 프로젝트 `pass`의 `aos ≤ tca ≤ los` (`db/schema.sql:70`) |

```sql
-- 없는 위성 번호(1)로 통과를 넣어 보기 → FK가 막는다
INSERT INTO pass VALUES (999999, 1, 1, '2026-12-10 00:00:00', '2026-12-10 00:01:00', '2026-12-10 00:02:00', 10);
-- ERROR 1452 ... a foreign key constraint fails  ← 오류 메시지 읽는 연습
```

**인덱스** = 책 뒤의 "찾아보기". 없으면 처음부터 끝까지 다 넘겨 봐야 한다(전체 스캔).

```sql
EXPLAIN SELECT * FROM pass WHERE aos_utc BETWEEN '2026-12-10 12:00:00' AND '2026-12-10 13:00:00';
-- type=ALL, rows=217  → 217줄을 다 본다

CREATE INDEX ix_pass_aos ON pass (aos_utc);
EXPLAIN SELECT * FROM pass WHERE aos_utc BETWEEN '2026-12-10 12:00:00' AND '2026-12-10 13:00:00';
-- type=range, key=ix_pass_aos, rows=3  → 찾아보기로 3줄만

DROP INDEX ix_pass_aos ON pass;   -- 원래대로
```
- `EXPLAIN` = "이 쿼리를 어떻게 실행할 계획인가"를 보여 준다. DBA가 가장 자주 쓰는 도구
- 인덱스의 대가: 넣기·고치기 때마다 찾아보기도 고쳐야 해서 쓰기가 느려지고 공간을 차지한다
- 217줄에선 차이를 못 느끼지만, 프로젝트 텔레메트리(30만 줄)나 실제 운영(수억 줄)에선 결정적이다

**프로젝트에서 나오는 곳:** `db/schema.sql:64~70` — `pass`의 UNIQUE·인덱스·FK·CHECK. 프로젝트 모듈 1에서 하나씩 이유를 본다.

**연습**
1. `satellite`에서 이미 있는 `norad_id`로 한 줄 더 넣으면 무슨 오류가 나나?
2. `pass`에서 `station_id`로 찾는 쿼리의 `EXPLAIN`을 보고 어떤 키를 쓰는지 확인 (FK를 만들면 인덱스가 자동으로 생긴다)

<details><summary>답</summary>

1. `INSERT INTO satellite (norad_id, name) VALUES (22490, 'TEST');` → `ERROR 1062 Duplicate entry '22490' for key 'PRIMARY'`
2. `EXPLAIN SELECT * FROM pass WHERE station_id = 1;` → `possible_keys`에 `station_id`가 보인다. 다만 217줄 중 73줄(1/3)이라 옵티마이저가 그냥 전체 스캔(ALL)을 고를 수 있다 — "인덱스가 있다고 항상 쓰는 건 아니다"(프로젝트 모듈 7에서 다시 나온다)
</details>

---

## B7. 한 단계 더 — 프로젝트 코드에 나오는 것들

**서브쿼리** = 쿼리 안의 쿼리
```sql
-- 고도각 85도 넘는 통과가 있었던 위성 이름
SELECT name FROM satellite
WHERE norad_id IN (SELECT norad_id FROM pass WHERE max_elevation_deg > 85);
```

**날짜 계산**
```sql
SELECT pass_id, TIMESTAMPDIFF(SECOND, aos_utc, los_utc) AS seconds FROM pass ORDER BY seconds DESC LIMIT 3;  -- 가장 긴 통과
SELECT aos_utc, aos_utc + INTERVAL 9 HOUR AS kst FROM pass LIMIT 3;                                         -- UTC → 한국 시간
```

**윈도 함수 `ROW_NUMBER()`** — 묶음 안에서 순번 매기기. "위성마다 가장 최근 것 하나"를 고를 때 쓴다.
```sql
-- 위성마다 가장 높이 지나간 통과 하나씩
SELECT * FROM (
  SELECT norad_id, pass_id, max_elevation_deg,
         ROW_NUMBER() OVER (PARTITION BY norad_id ORDER BY max_elevation_deg DESC) AS rn
  FROM pass
) t
WHERE rn = 1;
```
**프로젝트에서 나오는 곳:** `app/ingest.py:64` — 위성마다 **가장 최근 TLE** 하나를 같은 방법으로 고른다.

**연습:** 지상국마다 가장 오래 지속된 통과 하나씩 (지상국 번호, pass_id, 초)

<details><summary>답</summary>

```sql
SELECT * FROM (
  SELECT station_id, pass_id, TIMESTAMPDIFF(SECOND, aos_utc, los_utc) AS sec,
         ROW_NUMBER() OVER (PARTITION BY station_id ORDER BY TIMESTAMPDIFF(SECOND, aos_utc, los_utc) DESC) AS rn
  FROM pass
) t WHERE rn = 1;
```
</details>

---

## B8. 서버가 여러 대일 때 맛보기

`study` DB는 Primary(대전)에 만들었는데, 서울·제주에도 있다. **복제** 덕분이다.

```bash
# 서울 Replica에 접속해서
docker exec -it gs-replica-seoul mariadb -uroot -prootpw study
```
```sql
SELECT COUNT(*) FROM memo;     -- 지금 개수 확인
```
다른 터미널에서 Primary에 `INSERT INTO memo (title) VALUES ('복제 확인');` 후, 서울에서 다시 `SELECT COUNT(*) FROM memo;` → 1 늘었다.

- Primary는 바뀐 내용을 **binlog**라는 일지에 적고, Replica는 그 일지를 받아 똑같이 따라 한다
- Replica는 읽기 전용(`read_only`)으로 둔다. 거기서 직접 고치면 원본과 어긋난다 — 프로젝트 모듈 8에서 일부러 사고를 내 본다

**여기까지 왔으면** `docs/학습가이드.md` 모듈 0으로 간다. B0에서 한 "이 프로젝트를 한 문단으로"를 이제 표·컬럼 이름까지 넣어 다시 말해 보면 준비 완료.

---

## 자주 보는 오류

| 오류 | 뜻 | 흔한 원인 |
|---|---|---|
| `ERROR 1064 ... syntax` | 문법 틀림 | 쉼표·따옴표·괄호 빠짐, 예약어 철자 |
| `ERROR 1054 Unknown column` | 없는 컬럼 | 컬럼 이름 오타, 별칭 안 붙임 |
| `ERROR 1146 Table doesn't exist` | 없는 테이블 | DB를 안 고름(`USE study;`) |
| `ERROR 1062 Duplicate entry` | PK/UNIQUE 중복 | 이미 있는 값 |
| `ERROR 1452 foreign key constraint fails` | FK 위반 | 부모 표에 없는 값 |
| 아무 반응 없이 `->` 프롬프트 | 문장이 안 끝남 | 세미콜론 `;` 빠짐 → `;` 입력 |
