# codespace

Markdown 파일에 포함된 URL을 수집해서 콘텐츠와 제목을 저장하고, 처리 완료된 파일을 이동하는 자동화 스크립트를 제공합니다.
GitHub Actions에서 PR/커밋 발생 시 실행되며 로그는 아티팩트로 업로드됩니다.

## 동작 개요
- `md_inbox/` 하위의 모든 `.md` 파일을 재귀적으로 탐색
- 각 파일에서 `http/https` URL 추출
- URL의 콘텐츠를 HTML에서 사람/LLM이 읽기 쉬운 형태로 정제(기본: Markdown)
- 결과를 `outputs/` 하위에 JSONL로 저장
- SQLite에 URL 결과/상태를 저장 (`outputs/url_results.sqlite`)
- 실패한 URL은 `fail` 상태로 저장하고 다음 실행 시 최대 4회까지 재시도
- 처리 완료된 `.md` 파일은 `md_done/` 으로 이동
- 실행 로그는 `logs/md_url_crawler.log`에 기록 (GitHub Actions artifact 업로드)

## 설치 및 로컬 실행
```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python scripts/md_url_crawler.py --input-dir md_inbox --done-dir md_done --output-dir outputs
```

## GitHub Actions
`pull_request` 또는 `push` 발생 시 자동 실행됩니다. 로그는 `md-url-crawl-logs` 아티팩트로 업로드됩니다.

## 출력 포맷 (JSONL)
각 줄은 다음 필드를 포함합니다.
- `source_md`: 원본 Markdown 파일 경로 (input 기준 상대경로)
- `url`: 수집 대상 URL
- `status`: `ok` 또는 `fail`
- `error`: 오류 메시지 (없으면 `null`)
- `title`: 추출된 문서 제목
- `content`: 정제된 본문
- `fetched_at`: 수집 시각 (UTC ISO8601)

## SQLite 저장
`outputs/url_results.sqlite`에 다음 정보를 저장합니다.
- `url`, `source_md`, `status`, `error`, `title`, `content`, `fetched_at`
- `attempts`: 현재까지의 시도 횟수

## 확장 아이디어
- `content` 결과를 기반으로 요약/태그 생성 (LLM 사용)
- URL 중복 처리 및 캐시
- 추가 컨텐츠 파서(Firecrawl 외: trafilatura, newspaper3k, readability-lxml 등) 선택 기능
