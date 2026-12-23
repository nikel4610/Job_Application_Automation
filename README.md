# 채용공고 분석 및 지원 관리 자동화

공고의 필수 조건과 우대사항을 두 버전의 이력서와 대조합니다. 로컬 Ollama 모델이 근거를 고르면 Python이 같은 프로젝트에서 수행한 일인지, 경력과 학력 조건을 충족하는지 다시 검사합니다. 사용자는 추천 이력서와 근거 페이지, 직접 확인할 항목을 보고 지원 여부를 결정합니다.

## 현재 동작

| 단계 | 처리 내용 | 확인할 사항 |
| --- | --- | --- |
| [공고 수집](src/collection/) | 사이트별 목록 검색, 사람인 상세 HTML과 세 사이트의 수동 JSON 입력 | 검색 링크와 분석 가능한 본문을 구분합니다. |
| [근거 분석](src/analysis/) | 조건 추출, 이력서 근거 선택, 모델 재검토와 Python 판정 | 원문 인용과 검토 사유를 함께 남깁니다. |
| [지원 관리](src/job_store.py) | SQLite에 공고 수정본과 추천·지원 이력 저장 | 마감 및 지원 완료 이후 공고는 추천에서 제외합니다. |

사람인은 승인 키가 있으면 공식 API를 우선 사용하고, 키가 없거나 요청이 실패하면 사이트 최신순 목록을 조회합니다. 원티드와 잡코리아는 Chrome에서 필터를 확인합니다. 자동 조회 중 원티드 접근 차단과 잡코리아 보안문자가 관찰됐습니다. 이 경우 검색 실패로 기록하고 수동 입력을 사용할 수 있습니다.

본문 이미지와 실제 근무지, 제출 조건은 원문에서 확인해야 합니다. 현재 명령은 로컬에서 실행합니다. Windows 로그인과 한국 시간 오전 10시에 [n8n 워크플로우](daily-workflow.json)가 당일 수집·분석을 시작하고 날짜별 추천 목록과 Windows 알림을 만듭니다. [실행 조건](docs/usage.md#로컬-예약-실행)을 확인하세요. 지원서를 자동 제출하지 않습니다.

## 예약 실행과 결과 확인

Windows 작업 스케줄러가 로그인할 때 [백그라운드 실행기](src/start_background.py)를 시작합니다. [n8n](daily-workflow.json)이 한국 시간 오전 10시에 [FastAPI](src/api.py)를 호출합니다. PC가 꺼져 있었다면 오전 10시 이후 로그인할 때 당일 작업을 확인합니다. 실행 중에는 PC가 절전 상태에 들어가지 않아야 합니다.

1. **수집** · 사람인 목록에서 미분석 공고를 선별하고 기존 추천 공고의 접수 상태도 확인합니다. 사이트 조회 실패와 신규 공고 0건을 구분합니다.
2. **분석** · [일일 처리 코드](src/daily.py)는 Ollama가 한 건을 분석하는 동안 다음 공고의 본문을 수집합니다. 본문 요청은 한 번에 하나만 보내며 모델 호출도 순차 처리합니다. 처리 시간 단축 폭은 아직 측정하지 않았습니다.
3. **저장과 알림** · 공고별 결과를 SQLite와 JSON에 저장하고 처리가 끝나면 날짜별 추천 목록을 만들고 Windows 알림을 요청합니다. 실패하거나 직접 확인해야 하는 공고는 별도로 표시합니다.

오전 10시부터 오후 11시 30분까지 30분마다 당일 진행 상태를 확인합니다. 이미 완료한 날에는 다시 검색하지 않습니다. 중단된 작업은 남아 있는 공고부터 이어갑니다. 설정과 실행 조건은 [로컬 예약 실행](docs/usage.md#로컬-예약-실행)을 참고하세요.

### Obsidian 연동 (선택)

Vault에 `20-Areas/Career` 폴더가 있을 때 저장소 루트에서 아래 명령을 실행합니다. 따옴표 안의 경로를 본인의 Vault 경로로 바꿉니다.

```powershell
.\.venv\Scripts\python.exe -X utf8 -m src.export_obsidian "D:\ExampleVault"
```

[내보내기](src/export_obsidian.py)는 로컬 DB와 일일 기록을 읽어 `20-Areas/Career/채용공고`에 노트를 만듭니다. Windows 작업 스케줄러에 별도로 등록하면 로그인 중 1분 간격으로 갱신할 수 있습니다. 동기화는 사이트 검색이나 모델 분석을 실행하지 않습니다.

- **채용공고 목록** · 지원 또는 검토 후 지원으로 분류된 사람인 공고를 직무명 링크와 마감일로 표시합니다. 공고 번호별로 최신 버전을 사용하고 마감 또는 지원 완료 이후의 공고는 제외합니다.
- **날짜별 노트** · 수집 결과, 이력서 추천, 확인할 조건과 분석 파일 링크를 보관합니다. 자동 갱신 영역 아래의 개인 메모는 유지합니다.

### 진행률 조회

예약 실행용 API가 켜져 있으면 PowerShell에서 현재 단계와 마지막으로 저장된 처리 건수를 조회합니다. 서버가 꺼져 있어도 두 번째 명령으로 오늘의 저장 기록을 읽을 수 있습니다.

```powershell
Invoke-RestMethod http://127.0.0.1:18761/daily/progress
.\.venv\Scripts\python.exe -X utf8 -m src.daily
```

| 확인할 값 | 의미 |
| --- | --- |
| `stage`, `updated` | 현재 단계와 마지막 저장 시각. 명령줄 조회에서는 실행 중인 서버의 세부 단계가 보이지 않습니다. |
| `total`, `processed`, `remaining`, `percent` | 전체 대상, 처리한 공고, 남은 공고, 처리율 |
| `done`, `recommendations` | 분석을 완료한 공고와 그중 추천한 공고 |
| `issues` | 본문 수집 실패(`detail_error`), 분석 실패(`failed`), 고용형태 확인 대기(`review_employment`)의 합계 |
| `unchanged`, `closed`, `excluded` | 변경 없는 기존 추천, 마감, 그 밖의 제외 공고 |

처리율이 100%여도 확인할 공고가 남을 수 있습니다. `stage`가 `completed`이면 날짜별 TXT에서 추천 목록과 직접 확인할 공고를 볼 수 있습니다. 오류가 발생한 공고는 일일 JSON의 `queue`에서 `status`와 `reason`을 확인합니다.

### 공고를 판정하는 기준

- **고용형태** · 사람인 목록에 ‘정규직 외’로 표시돼도 본문을 먼저 수집합니다. 직무별 고용형태가 다르면 해당 직무의 근거를 확인합니다. 계약 후 정규직 전환만 가능하거나 직무를 구분하기 어려우면 확인 대상으로 남깁니다.
- **본문과 이미지** · 본문이 짧으면 업무와 자격·우대 조건이 함께 있는 이미지 대체 문구를 확인합니다. OCR 시험에서 기술 용어 오독이 발생해 OCR 결과는 자동 추천에 사용하지 않습니다.
- **조건과 근거** · 반복된 조건은 원문 줄과 항목을 대조합니다. ‘학사 이상 (석사 우대)’처럼 필수와 우대가 한 줄에 있으면 각각의 근거를 평가합니다. 모델이 조건을 하나도 추출하지 못하면 명시된 업무·요건 아래의 글머리표를 다시 확인합니다.
- **재시도** · 상세 페이지 연결 종료나 시간 초과는 한 번 더 시도합니다. 원문 검증 실패나 불완전한 모델 응답은 원인을 기록하고 다음 공고로 넘어갑니다. 예를 들어 `source:empty`는 평가할 조건을 찾지 못한 경우입니다.

### 동일 공고 121건으로 확인한 변화

| 항목 | 개선 전 | 개선 후 |
| --- | ---: | ---: |
| 분석 완료 | 59건 (48.8%) | 86건 (71.1%) |
| 분석 완료 중 추천 후보 | 44건 | 61건 |
| 직접 확인 필요 | 62건 | 33건 |
| 근무지 기준 제외 | 0건 | 2건 |

추가로 분석한 27건은 이전 분석 실패 19건, 본문 복구 2건, 정규직 지원 근거를 확인한 6건입니다. 기존 추천 중 여러 직무의 조건이 섞인 2건은 보류했습니다.

기존 성공 건의 모델 응답을 재사용하고, 추출 조건이 바뀐 공고는 근거 선택과 재검토를 다시 실행했습니다. 결과는 동일 표본에서 분석을 마친 비율을 보여 줍니다. 추천 정확도와 전체 실행 시간은 이 비교로 판단할 수 없습니다. 실제 공고와 이력서는 저장소에 포함하지 않습니다.

## 빠른 시작

Windows PowerShell과 Python 3.13 기준입니다. 저장소 루트에서 실행합니다. 단위 테스트에는 이력서, API 키, 모델 서버가 필요하지 않습니다.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v
```

### 가상 공고로 저장과 중복 확인

아래 예시는 외부 주소에 접속하지 않습니다. 임시 폴더에 가상 공고를 두 번 넣어 상태와 등록 건수를 확인합니다. 실제 공고 DB는 변경하지 않습니다.

```powershell
@'
from pathlib import Path
from tempfile import TemporaryDirectory
from src.collection.sources import normalize
from src.collection.ingest import store
from src.job_store import database, listing

job = normalize({"url": "https://www.wanted.co.kr/wd/123",
                 "text": "가상기업\n품질 담당자\n필수 조건\n• 제품 검사 경험"})
with TemporaryDirectory() as folder:
    root = Path(folder)
    for _ in range(2):
        print(store(job, root / "collected")[0])
    with database(root) as db:
        print(len(list(listing(db))))
'@ | .\.venv\Scripts\python.exe -X utf8 -
```

예상 출력은 순서대로 `new`, `duplicate`, `1`입니다.

### 실제 공고 분석

1. [프로필 준비](docs/profiles.md)를 따라 두 PDF와 검토한 추출 구간을 준비합니다. 추출기는 기본 프로필을 생성합니다. 추천 목록에 쓰는 확장 프로필은 별도로 준비해야 합니다.
2. [수집과 지원 관리](docs/usage.md)를 참고해 사용 가능한 공고를 `data/inbox/`에 넣습니다. 로컬 Ollama에서 `qwen3.5:9b`를 사용할 수 있어야 합니다.
3. 아래 예시의 플랫폼과 번호를 가져온 공고에 맞게 바꿉니다.

```powershell
.\.venv\Scripts\python.exe -X utf8 -m src.collect_postings --import-files data/inbox
.\.venv\Scripts\python.exe -X utf8 -m src.analyze_posting 123 --platform saramin
.\.venv\Scripts\python.exe -X utf8 -m src.job_store recommend
.\.venv\Scripts\python.exe -X utf8 -m src.job_store history saramin 123
```

`recommend`는 현재 공고 버전의 마지막 확장 프로필 결과가 ‘지원’ 또는 ‘검토 후 지원’인 경우만 보여 줍니다. `history`에서는 이전 판정과 지원 상태 변경을 확인할 수 있습니다. 분석 JSON의 `prediction.review_queue`에서 확인할 조건을 찾고 `evidence.references`에서 인용한 문장과 PDF 페이지를 대조합니다.

### 로컬 분석 API

확장 프로필과 Ollama를 준비한 뒤 저장소 루트에서 실행합니다. 응답에 이력서 인용문이 포함되므로 로컬에서만 사용합니다.

```powershell
.\.venv\Scripts\python.exe -m uvicorn src.api:app --host 127.0.0.1 --port 8000
```

[POST /analyze](src/api.py)에 수집한 공고의 JSON을 보냅니다. 필수 항목은 공고 주소 `url`과 본문 `text`입니다. 주소는 사이트와 공고 번호 확인에만 사용합니다. 회사명과 직무명은 본문 첫 두 줄에 쓰거나 `company`, `role`로 전달합니다. 수집 시각 `collected_at`은 시간대를 포함한 ISO 형식이며 생략하면 현재 시각을 씁니다.

성공하면 공고와 분석 결과를 로컬에 저장합니다. 응답의 `platform`, `id`, `version`은 공고 버전을 나타냅니다. `prediction.recommendation`은 추천 이력서, `prediction.review_queue`는 확인 목록, `evidence.conditions`와 `evidence.references`는 조건별 판단과 인용 근거입니다. 같은 본문을 다시 보내면 공고 버전은 유지하고 분석은 다시 실행합니다.

오류는 HTTP 상태와 `detail`로 구분합니다. 422는 빈 본문(`empty_body`) 또는 입력 오류, 409는 지원 완료 이후(`applied`), 마감(`closed`), 평가 보류(`reserved`), 이전 버전(`stale`)입니다. 503은 프로필 오류, 502는 모델 호출·응답 검증 실패, 504는 모델 시간 초과입니다.

## 저장소 구성

| 경로 | 역할 |
| --- | --- |
| [src/](src/) | 수집·분석·지원 관리 명령과 PDF 추출 |
| [src/collection/](src/collection/) | 사이트 조회, 입력 검증, 본문 정제와 저장 |
| [src/analysis/](src/analysis/) | Ollama 호출, 조건 분리, 근거 및 추천 검증 |
| [src/daily.py](src/daily.py) · [src/daily_report.py](src/daily_report.py) | 일일 처리와 재시도, 진행률 집계와 추천 목록 작성 |
| [tests/](tests/) | 가상 자료를 사용하는 회귀 테스트 |
| [experiments/](experiments/) | [검색 실험과 모델 비교](docs/experiments.md), 단일 호출 실험 및 채점 |
| [docs/](docs/) | 프로필 설정, 실행 절차와 결과 해석 |

### 로컬 파일 위치

| 경로 | 저장 내용 |
| --- | --- |
| `data/search_config.json` | 개인 검색 조건 |
| `data/daily/` | 날짜별 검색 결과와 진행 상태(JSON), 완료 후 추천 목록(TXT) |
| `data/n8n-home/` | 로컬 n8n 설정과 실행 이력 |
| `data/discovery/` · `data/collected/` | 조회 기록과 정제된 본문 |
| `data/results/` · `data/jobs.sqlite3` | 분석 결과와 지원 이력 |
| `data/experiments/resume_order/` | 이력서 순서 교환과 경험 제거 비교 |
| `data/experiments/job_search/` | 검색 경로별 결과와 진단 자료 |
| `data/experiments/single_pass/` · `data/experiments/stage_comparison/` | 단일 호출과 단계별 분석 비교 |
| `data/experiments/profile_controls/` · `data/experiments/comparisons/` | 가상 이력서 대조와 날짜별 비교 기록 |

## 개인 데이터 관리

이력서, 검색 설정, 공고 본문, 모델 응답, 지원 내역과 `data/jobs.sqlite3`는 Git에서 제외하는 `data/`에 둡니다. 검색 요청은 외부 사이트로 전달되고 이력서 분석은 로컬 Ollama에서 실행됩니다. 추출기의 연락처 검사는 일부 패턴만 탐지합니다. 원문과 실행 로그를 공유하기 전에 직접 확인하세요.
