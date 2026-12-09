---
description: SQL 문장 하나(또는 파일:줄)를 입문자용으로 한 줄씩 풀어 준다
---
사용자는 SQL 입문자다. 아래 SQL(또는 `파일:줄`이면 그 위치의 SQL)을 풀이한다: $ARGUMENTS

1. 한 문장 요약: 이 쿼리가 "무엇을 묻거나 바꾸는지" 일상 말로.
2. 실행 순서대로(FROM → WHERE → GROUP BY → HAVING → SELECT → ORDER BY → LIMIT) 한 절씩 풀이. 각 절이 이 프로젝트의 어떤 테이블·컬럼을 쓰는지 짚는다.
3. 처음 보는 문법(예: `FOR UPDATE`, `ON DUPLICATE KEY UPDATE`, `ROW_NUMBER() OVER`)은 `docs/SQL기초.md`의 해당 레슨(B번호)이나 `docs/학습가이드.md` 모듈을 알려 준다.
4. 연습 DB `study`에서 돌려 볼 수 있는 비슷한 쿼리 하나를 제안한다(데이터를 바꾸는 쿼리면 `START TRANSACTION` … `ROLLBACK`으로 감싼다).
