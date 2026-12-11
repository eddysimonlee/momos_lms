# CLAUDE.md

Claude Code가 이 저장소에서 작업할 때 읽는 안내다. 작업 규칙의 원본은 `AGENTS.md`이고, 이 파일은 그 내용을 불러온 뒤 Claude가 자주 놓치는 브랜치·배포·Supabase 주의사항을 덧붙인다. 두 파일이 다르면 `AGENTS.md`의 'LMS 운영·동기화·배포 고정 규칙'과 사용자가 대화에서 말한 내용을 따른다.

@AGENTS.md

## 브랜치: 알파 먼저, 리얼은 요청이 있을 때만

| 브랜치 | 용도 | 배포 대상 |
| --- | --- | --- |
| `alpha` | **기본 작업 브랜치**(테스트 서비스) | https://momos-lms-alpha.onrender.com, 알파 전용 DB |
| `release/v1` | **운영(리얼)**, 원격 기본 브랜치 | 실서비스, 실 DB |

- 원격: `origin` = GitHub `momoscoffee-lms/momos_lms`. 실제 주소는 `git remote -v`로 확인한다.
- 작업 시작 전 `git status`로 현재 브랜치와 커밋하지 않은 변경을 확인한다. 남의 미커밋 작업을 덮어쓰거나 버리지 않는다.
- 작업은 최신 `alpha`에서 하고, **작업 1건 = 커밋 1개**로 남긴다. 커밋·push는 사용자가 검증 결과와 미리보기를 보고 승인한 뒤에만 한다. 커밋만 요청받았으면 push는 하지 않는다.
- `release/v1`은 "리얼에도 반영해줘"처럼 명시적인 운영 반영 요청이 있을 때만, 알파에서 확인한 커밋을 cherry-pick 한다. 운영 브랜치에서 빌드와 모든 테스트를 다시 돌린 뒤 승인 범위 안에서만 push 한다.
- `v1_content.json` 충돌은 손으로 풀지 않고 `python3 v1_build.py`를 다시 돌린다.

## 배포 구조: Render + 환경변수

- 브라우저 → Render(Docker, `Dockerfile`, `CMD python3 server.py`) → Supabase PostgreSQL과 비공개 Storage.
- 브랜치에 push 하면 Render가 해당 서비스(알파/리얼)를 배포한다. push 성공, 서비스 상태 응답, 해당 커밋의 실제 배포 완료는 각각 확인한 것만 보고한다.
- **저장소에는 `.env` 파일이 없다.** 모든 설정과 비밀값은 Render 환경변수에 있고, 서버마다 자기 DB를 본다(알파 DB를 운영으로 복사하지 않는다).
- 코드가 읽는 주요 키(값은 절대 출력·기록하지 않는다):
  - Supabase·DB: `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `LMS_DATABASE_URL`, `LMS_STORAGE_BUCKET`, `LMS_DB_POOL`
  - LMS: `LMS_PUBLIC_URL`, `LMS_TOKEN_KEY`, `LMS_ADMIN_EMAILS`, `LMS_TRIAL`, `LMS_CACHE_DIR`, `LMS_DATA_DIR`, `LMS_SYNC_KEY`(로컬 `drive_pull.py`용 사람별 키), `LMS_SYNC_URL`
  - WORKS 로그인: `WORKS_CLIENT_ID`, `WORKS_CLIENT_SECRET`, `WORKS_REDIRECT_URL`, `WORKS_DOMAIN` 등
  - 그 밖: `ERP_*`(메일·초대), `PORT`, `RENDER_EXTERNAL_URL`
- 고치지 않는 것: `Dockerfile`, `.dockerignore`, `deploy/`, Render·Supabase·WORKS 설정과 환경변수. 바꿔야 하면 이재현에게 넘긴다.
- **새 서버 파일(`.py`)을 만들지 않는다.** 배포 파일 목록이 `.dockerignore`(`!이름`)와 `Dockerfile` COPY로 고정돼 있어서 새 파일은 배포에서 빠지고 서비스가 켜지지 않는다. `deploy_files_test.py`가 이를 잡는다.
- 키·비밀번호·토큰은 코드, 파일, 커밋, 대화 어디에도 적지 않는다. `.env` 파일을 만들 일이 생기면 커밋하지 않는다.

## Supabase 연동(`cloud.py`) 수정 시 주의

`cloud.py`는 클라우드 실행의 DB 연결, Storage 저장, 백업을 맡는다. 로컬 실행(`server.py`, SQLite)은 이 파일 없이 동작한다. 실 DB와 실사용자 데이터에 바로 닿는 파일이므로 아래를 지킨다.

- `Config.from_env()`의 검증을 느슨하게 하거나 끄지 않는다. 지금 검사하는 것: 필수 키 4개 존재, `SUPABASE_URL` 형식(`https://<20자>.supabase.co`), DB 계정은 앱 전용 `lms_app`(Session pooler 5432, 사용자명 `lms_app.<project-ref>`), 같은 Supabase 프로젝트 여부, `LMS_PUBLIC_URL`은 공용 HTTPS 주소. `postgres` 관리자 계정으로 접속하게 바꾸지 않는다.
- `SUPABASE_SERVICE_ROLE_KEY`는 서버 전용이다. 로그, 오류 메시지, 화면, 응답에 나가지 않게 한다(`Config`는 `repr=False`). 공개(anon) 키로 대신하지 않는다.
- DB 구조와 저장 형식은 `deploy/002_lms.sql`이 기준이고, 사람이 Supabase SQL Editor에서 한 번 실행한다. 서버 시작 시 스키마를 자동으로 만들거나 바꾸는 코드, `DROP`·자동 재시도를 넣지 않는다.
- `postgres_sql()`은 기존 SQLite 문법을 PostgreSQL로 옮기는 고정 변환이다. 값은 항상 바인딩으로 넘기고 SQL 문자열에 이어 붙이지 않는다.
- 연결 수(`LMS_DB_POOL`, 기본 8, 4~40)는 Supabase 연결 한도 안에서만 바꾼다.
- 저장 형식, 기존 교육 기록·체크를 읽는 방식, 로그인·권한(`works_auth.py`, `access.py`)을 바꾸면 반영 기록 `rules`에 '서비스 코드 변경'과 무엇이 바뀌는지 적고, `release/v1`에 넣기 전에 쉬운 말로 다시 알리고 확인받는다.
- 바꾼 뒤에는 모든 Python(`*_test.py`)·JavaScript(`*_test.cjs`) 테스트를 돌린다. 실제 Supabase 연결은 로컬 테스트로 검증되지 않으므로 알파 배포 뒤 `/api/health` 응답과 로그인·저장 동작을 확인한다.

## 확인 순서(요약)

필요하면 원본 색인 재생성 → `python3 v1_build.py` → 모든 `*_test.py`·`*_test.cjs` → `python3 v1_preview.py` → 미리보기 확인 → 사용자 승인 → 커밋(·승인 시 push). 실패한 검사나 고정 호환 지문(`approvedLegacyLessons`)을 우회하거나 다시 만들지 않는다.
