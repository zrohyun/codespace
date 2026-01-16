# codespace

Markdown 파일 하위의 URL을 수집하고 URL 콘텐츠/타이틀을 저장하는 간단한 크롤러입니다.

## 동작 방식

1. `SOURCE_DIR` 아래 모든 `*.md` 파일에서 `http/https` URL을 파싱합니다.
2. 각 URL의 HTML을 가져와 본문을 Markdown 형태로 정제하고 타이틀을 저장합니다.
3. 결과를 `OUTPUT_DIR`에 JSONL로 저장합니다.
4. 처리된 Markdown 파일은 `PROCESSED_DIR`로 이동합니다.
5. GitHub Action 실행 시 로그를 `artifacts/url_crawl.log`에 남기고 artifact로 업로드합니다.

## 로컬 실행

```bash
python -m pip install -r requirements.txt
SOURCE_DIR=content PROCESSED_DIR=processed OUTPUT_DIR=output LOG_FILE=artifacts/url_crawl.log \
  python scripts/collect_urls.py
```

## 환경 변수

| 변수 | 기본값 | 설명 |
| --- | --- | --- |
| `SOURCE_DIR` | `content` | Markdown 파일이 위치한 디렉터리 |
| `PROCESSED_DIR` | `processed` | 처리 완료된 Markdown 이동 위치 |
| `OUTPUT_DIR` | `output` | URL 결과 저장 위치 |
| `LOG_FILE` | `artifacts/url_crawl.log` | 로그 파일 경로 |

## 출력 예시 (JSONL)

```json
{"url":"https://example.com","title":"Example Domain","content":"...","source_file":"notes/sample.md","fetched_at":"2024-01-01T00:00:00Z"}
```

## 향후 확장 아이디어

- LLM 요약/태그 생성 파이프라인 추가
- URL별 캐싱 및 재수집 정책 설정
