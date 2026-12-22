# 채용공고 분석 및 지원 관리 자동화

공고의 필수 조건과 우대사항을 두 버전의 이력서와 대조합니다. 로컬 Ollama 모델이 근거를 고르면 Python이 같은 프로젝트에서 수행한 일인지, 경력과 학력 조건을 충족하는지 다시 검사합니다. 사용자는 추천 이력서와 근거 페이지, 직접 확인할 항목을 보고 지원 여부를 결정합니다.

## 현재 동작

| 단계 | 처리 내용 | 확인할 사항 |
| --- | --- | --- |
| [공고 수집](src/collection/) | 사이트별 목록 검색, 사람인 상세 HTML과 세 사이트의 수동 JSON 입력 | 검색 링크와 분석 가능한 본문을 구분합니다. |
| [근거 분석](src/analysis/) | 조건 추출, 이력서 근거 선택, 모델 재검토와 Python 판정 | 원문 인용과 검토 사유를 함께 남깁니다. |
| [지원 관리](src/job_store.py) | SQLite에 공고 수정본과 추천·지원 이력 저장 | 마감 및 지원 완료 이후 공고는 추천에서 제외합니다. |

사람인은 승인 키가 있으면 공식 API를 우선 사용하고, 키가 없거나 요청이 실패하면 사이트 최신순 목록을 조회합니다. 원티드와 잡코리아는 Chrome에서 필터를 확인합니다. 자동 조회 중 원티드 접근 차단과 잡코리아 보안문자가 관찰됐습니다. 이 경우 검색 실패로 기록하고 수동 입력을 사용할 수 있습니다.

본문 이미지와 실제 근무지, 제출 조건은 원문에서 확인해야 합니다. 현재 명령은 로컬에서 실행합니다. FastAPI, n8n 예약 실행과 알림은 아직 연결하지 않았습니다. 지원서를 자동 제출하지 않습니다.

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

## 저장소 구성

| 경로 | 역할 |
| --- | --- |
| [src/](src/) | 수집·분석·지원 관리 명령, PDF 추출과 단일 호출 비교 도구 |
| [src/collection/](src/collection/) | 사이트 조회, 입력 검증, 본문 정제와 저장 |
| [src/analysis/](src/analysis/) | Ollama 호출, 조건 분리, 근거 및 추천 검증 |
| [tests/](tests/) | 가상 자료를 사용하는 회귀 테스트 |
| [experiments/](experiments/) | [검색 실험과 모델 비교](docs/experiments.md) |
| [docs/](docs/) | 프로필 설정, 실행 절차와 결과 해석 |

### 로컬 파일 위치

| 경로 | 저장 내용 |
| --- | --- |
| `data/search_config.json` | 개인 검색 조건 |
| `data/discovery/` · `data/collected/` | 조회 기록과 정제된 본문 |
| `data/results/` · `data/jobs.sqlite3` | 분석 결과와 지원 이력 |
| `data/experiments/resume_order/` | 이력서 순서 교환과 경험 제거 비교 |
| `data/experiments/job_search/` | 검색 경로별 결과와 진단 자료 |
| `data/experiments/single_pass/` · `data/experiments/stage_comparison/` | 단일 호출과 단계별 분석 비교 |
| `data/experiments/profile_controls/` · `data/experiments/comparisons/` | 가상 이력서 대조와 날짜별 비교 기록 |

## 개인 데이터 관리

이력서, 검색 설정, 공고 본문, 모델 응답, 지원 내역과 `data/jobs.sqlite3`는 Git에서 제외하는 `data/`에 둡니다. 검색 요청은 외부 사이트로 전달되고 이력서 분석은 로컬 Ollama에서 실행됩니다. 추출기의 연락처 검사는 일부 패턴만 탐지합니다. 원문과 실행 로그를 공유하기 전에 직접 확인하세요.
