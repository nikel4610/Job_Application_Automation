# 채용공고 분석 및 지원 관리 자동화

채용공고를 읽을 때마다 필수 조건과 우대사항을 나누고, 두 이력서에서 각 조건을 뒷받침할 경험을 찾아야 합니다. 이 프로젝트는 그 과정을 자동화해 **어떤 이력서를 선택할지, 어떤 조건을 직접 확인해야 할지** 판단하는 데 필요한 근거를 제공하는 것이 목표입니다.

직접 입력한 공고를 로컬 Ollama의 Qwen3.5 9B로 분석합니다. 모델이 고른 근거를 Python에서 다시 검사하고, 원문을 대조해야 하는 조건을 구분합니다. 지원 여부 결정과 제출은 사용자가 직접 합니다.

## 현재 구현 범위

| 단계 | 처리 방식 | 확인할 결과 |
| --- | --- | --- |
| PDF 추출 | 지정한 구간을 읽고 치환 규칙 적용 | 문서별 항목과 출처 페이지 |
| 공고 분석 | 조건 추출 → 근거 선택 → 재검토 | 조건별 판정과 추천 문서 |
| 근거 검증 | 학위·경력 하한, 기술과 수행 행동, 같은 경험에 속하는지 검사 | 필수 확인과 참고 사항 |
| 검색 실험 | 공개 검색 결과에서 채용 플랫폼별 공고 번호 구분 | 검색어별 링크와 오류 |

검색 실험은 분석기와 별도로 실행합니다. 검색 결과만으로 접수 상태를 판단하지 않습니다. n8n 예약 실행과 알림은 후속 작업입니다.

## 원문 근거를 남기는 방법

[추출 코드](src/extract_profiles.py)는 사람이 지정한 페이지와 줄 범위를 읽습니다. 예를 들어 프로젝트 설명이 두 페이지에 걸쳐 있으면 두 구간을 한 항목으로 합치고, 원문을 다시 확인할 수 있도록 양쪽 페이지 번호를 남깁니다.

아래는 가상 자료로 만든 출력의 일부입니다.

```json
{
  "automation": {
    "projects": [
      {
        "pages": [1, 2],
        "text": "[회사] 주간 보고서 작성 자동화"
      }
    ]
  }
}
```

- PDF의 SHA-256이나 pypdf 버전이 설정과 다르면 추출을 중단합니다. 문서가 바뀌면 기존 줄 번호가 다른 내용을 가리킬 수 있기 때문입니다.
- 지정한 범위가 잘못됐거나 치환 후 내용이 비어 있으면 저장하지 않습니다. 이메일 기호, 휴대전화 번호, URL 등 일부 패턴이 남아 있어도 중단합니다.
- 두 이력서가 모두 검사를 통과하면 임시 파일을 최종 결과로 교체합니다. 실패한 경우 이전 결과가 남을 수 있으므로 실행 성공 여부를 확인해야 합니다.

## 빠른 시작

Windows PowerShell과 Python 3.13 기준입니다. 저장소 루트에서 실행합니다. [단위 테스트](tests/test_profiles.py)는 가상 입력을 사용하므로 이력서나 LLM 없이 실행할 수 있습니다.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

자동 테스트는 PDF 구간과 연락처 검사, 조건 분리, 근거 검증, 공고 링크 판별을 확인합니다. 모델을 직접 실행하는 비교 실험에는 별도의 로컬 입력이 필요합니다.

## 로컬 PDF로 실행하기

원본 PDF와 개인별 추출 설정은 저장소에 포함하지 않습니다. 직접 실행하려면 아래 파일을 준비합니다.

| 경로 | 용도 |
| --- | --- |
| `data/resumes/automation.pdf` | 업무 자동화용 이력서 |
| `data/resumes/data_engineer.pdf` | 데이터 엔지니어용 이력서 |
| `data/selection.json` | PDF별 SHA-256, 추출 구간, 치환 규칙 |
| `data/profiles/resumes.json` | 실행 시 생성되는 결과 |

### 1. 원문 구간 확인

다음 명령은 각 PDF의 해시와 pypdf가 읽은 줄 번호를 **로컬 터미널에 출력**합니다. 원문이 표시되므로 화면 공유나 출력 로그 보관에 주의하세요.

```powershell
@"
from pathlib import Path
from hashlib import sha256
from pypdf import PdfReader

for path in sorted(Path("data/resumes").glob("*.pdf")):
    print(path.name, sha256(path.read_bytes()).hexdigest())
    for page_no, page in enumerate(PdfReader(path).pages, 1):
        for line_no, line in enumerate(page.extract_text().splitlines(), 1):
            print(page_no, line_no, line)
"@ | .\.venv\Scripts\python.exe -X utf8 -
```

### 2. 추출 설정 작성

아래 예시를 `data/selection.json`에 UTF-8로 저장하고, 두 해시와 구간을 앞에서 확인한 값으로 바꿉니다. `replace`에는 가릴 문자열과 대체 문구를 지정합니다.

```json
{
  "pypdf": "7.4.0",
  "automation": {
    "sha256": "첫 번째 PDF의 SHA-256",
    "sections": {
      "projects": [[[1, 3, 4], [2, 1, 1]]]
    },
    "replace": {"예시기업": "[회사]"}
  },
  "data_engineer": {
    "sha256": "두 번째 PDF의 SHA-256",
    "sections": {
      "skills": [[[1, 3, 3]], [[1, 4, 4]]]
    },
    "replace": {}
  }
}
```

각 구간은 `[페이지, 시작 줄, 끝 줄]`로 표시합니다. 페이지와 줄은 1부터 세며 끝 줄도 포함합니다. 위 예시에서 `projects`는 두 구간을 합친 항목 하나이고, `skills`는 3번째 줄과 4번째 줄을 따로 저장한 항목 두 개입니다.

### 3. 추출 및 확인

```powershell
.\.venv\Scripts\python.exe src/extract_profiles.py
```

`Saved 2 local profiles`가 출력되면 결과 JSON의 각 항목을 해당 PDF 페이지와 대조합니다. 패턴 검사만으로 이름, 주소, 경력 등 모든 개인정보를 제거할 수 없습니다. 원본과 설정, 결과는 모두 Git에서 제외한 `data/` 아래에 보관합니다.

## 공고 한 건 분석

Ollama에 qwen3.5:9b를 준비하고 아래 형식의 입력을 data/postings/123.json에 UTF-8로 저장합니다. text는 줄바꿈으로 나눕니다.

~~~json
{"url":"https://example.org/123","text":"가상상사\n데이터 담당자\n필수 요건\n• SQL 활용\n우대 요건\n• 대시보드 개발\n상시 채용","reference":{"required":[4],"preferred":[6]},"manual":{"decision":"지원 의향 있음","resume":"data_engineer","reason":"SQL 경험"}}
~~~

~~~powershell
.\.venv\Scripts\python.exe src/analyze_posting.py 123
~~~

선택 입력인 reference(1부터 시작하는 정답 줄 번호)와 manual(본인 판단)은 모델에 보내지 않습니다. 이력서 키는 automation 또는 data_engineer입니다. 결과는 data/results/123/ 아래에 실행별로 저장됩니다. elapsed_seconds는 로딩을 포함한 로컬 요청 시간이고 ollama의 duration 값은 나노초입니다. 실행 후 모델을 내리도록 요청합니다.

[분석 코드](src/analyze_posting.py)는 공고 추출, 동일인의 경력 근거 탐색, 판정 재검토와 이력서 추천 순으로 같은 로컬 모델을 세 번 호출합니다. 본문이 완전히 같은 경력은 한 번만 평가하고 각 PDF의 페이지를 함께 남깁니다. stages에는 호출별 시간과 Ollama 지표가 저장됩니다.

- raw_extraction과 raw_review에서 첫 추출과 모델 재검토 결과를 볼 수 있습니다. prediction은 Python 검사를 거친 결과이고 comparison은 평가 기준과의 차이입니다.
- evidence.conditions에서 조건별 원문과 판정 변화를 확인합니다. model_ids는 모델이 처음 고른 번호, ids는 재검토에 사용한 근거 번호입니다. 최대 3개이며 빈 목록은 근거가 없다는 뜻입니다. evidence.references에서 각 번호의 이력서 원문과 페이지를 확인하세요. 이전 단일 근거 파일은 id를 사용합니다.
- logic은 선택 조건(OR), 동시 조건(AND), 예시(EXAMPLE), 기간(DURATION) 등을 나타냅니다. 총 경력을 관련 경력으로 환산하지 않습니다. 복합 문장의 구조나 수행 범위를 완전히 판별하지 못할 수 있습니다.
- final은 조건 판정이고 review_needed와 flags는 별도 확인 여부와 이유입니다. 복수 근거는 각각의 업무 맥락을 확인해야 합니다. missing_terms는 원문에 없는 표현을 보여 주며 누락 단어 수로 등급을 정하지 않습니다.
- evidence.submission에는 필수 문구와 제출 관련 문맥, 모델이 놓친 줄과 추가 검토할 줄을 남깁니다. 조건부 제출, 부정 표현, 동의어는 사람이 원문에서 확인해야 합니다.

추천 문서와 두 이력서의 소개 문구를 대조할 수 있습니다. 검토 전 모델 응답은 별도로 보관합니다.

### 근거를 확인하는 기준

[검토 정책](src/review_policy.py)은 공고 상단에 여러 줄로 표시된 학력 조건을 읽고 `prediction.education_checks`에 원문 위치와 판정을 남깁니다. 학위 정보가 없거나 전공·예외 조건을 더 확인해야 하면 검토 대상으로 표시합니다. 학력무관은 제한에서 제외합니다.

[수행 근거 검사](src/evidence_checks.py)는 어학 시험 성적과 외국어 업무 경험을 구분합니다. 검색 증강 생성(RAG)의 경우 모델 출력 검수만으로 검색 성능 개선을 인정하지 않습니다. 규칙이 인식하지 못한 동의어나 복합 조건은 원문과 대조해야 합니다.

기본 실행은 PDF 추출 결과를 사용합니다. 별도 검토한 확장 자료가 있다면 `--profile-v2`를 붙입니다. 이 옵션은 로컬 `data/profile-v2/profile.json`에서 `profiles`와 `experience_map`을 읽습니다. 기본 추출기로 이 파일을 자동 생성하지는 않습니다. 학력은 각 문서의 `education` 항목에 넣습니다. 경험 매핑의 키는 항목 텍스트의 UTF-8 SHA-256이며, 값은 같은 경험을 연결하는 `start`, `end`, `experience` 객체의 배열입니다. 학력처럼 수행 경험이 아닌 항목은 빈 배열을 사용합니다.

## 공개 공고 링크 검색 실험

검색어를 `data/step7/terms.txt`에 한 줄씩 작성합니다. 검색어는 외부 검색엔진에 전달되므로 공개 가능한 정보만 넣습니다. 아래 명령은 별도 의존성을 설치하고 [검색 실험](tests/search_probe.py)을 실행합니다.

~~~powershell
.\.venv\Scripts\python.exe -m pip install --target data/step7/packages ddgs==9.16.1
.\.venv\Scripts\python.exe -m tests.search_probe sample_run yahoo,mojeek
~~~

결과는 `data/step7/sample_run.jsonl`에 저장됩니다. 기존 파일을 보호하기 위해 재실행할 때는 다른 이름을 지정합니다. 실제 공고, 이력서, 검색어, 판정 결과는 모두 Git에서 제외한 `data/`에서 관리합니다.

## 경험과 검토 우선순위

[검토 코드](src/review_policy.py)는 연동과 장애 대응처럼 같은 경험에서 확인해야 하는 행동을 구분합니다. 선택 입력인 data/profiles/experience_map.json은 추출 항목의 UTF-8 본문 SHA-256을 키로, 원문 구간 목록을 값으로 사용합니다. 구간은 start(0부터 시작), end(끝 제외), experience(프로젝트 식별자)로 구성합니다. 같은 프로젝트에서 나온 문장에만 같은 식별자를 붙입니다. 파일이 없으면 항목별로 다른 식별자를 사용하므로 한 문장에 여러 경험이 섞인 경우 직접 확인해야 합니다.

- prediction.review_queue의 필수 확인과 참고를 먼저 봅니다. 세부 근거의 priority가 확인 완료여도 실제 수행 사실을 보증하지 않습니다. review_needed는 우선 확인이 필요한 항목에만 설정합니다. 검토용 내부 기록은 flags에 남습니다.
- raw_review.decision은 모델 의견입니다. prediction.decision은 최소 경력·예외와 근거 부족을 반영한 검토 의견입니다. 지원과 제출은 자동으로 진행하지 않습니다.
- data/evaluation_split.json에 holdout 배열을 두고 각 항목의 id에 공고 번호 문자열을 넣으면 분석 명령에서 해당 번호를 차단합니다. 평가용 입력과 정답은 Git에 올리지 않습니다.

가상 자료만 쓰는 단위 테스트와 별개로 Ollama가 실행 중일 때 아래 명령으로 가상 이력서 5건을 실제 모델에 입력할 수 있습니다. 각 결과는 data/controls에 보관합니다.

~~~powershell
.\.venv\Scripts\python.exe -X utf8 -m tests.profile_controls
~~~

## 실험 A · 보정 없는 단일 호출 비교

[실행기](src/baseline_a.py)는 공고 1건과 같은 사람의 두 이력서 전체를 한 요청에 담습니다. 공고는 줄 번호, 이력서는 버전 A와 B에 이어지는 1~48번을 붙입니다. 각 버전은 24개 항목이어야 합니다. 조건 분류, 경력 계산, 근거 추천, 재검토, 등급 변경을 실행하지 않습니다. 공통 JSON 형식 제약은 적용합니다.

1. data/evaluation_split.json의 validation에는 서로 다른 공고 12건의 id를 지정합니다. development는 번호 목록, holdout은 id를 가진 객체 목록입니다. 세 집합이 겹치지 않아야 합니다.
2. 각 data/postings/{id}.json의 text에 공고를 넣습니다. 1번 줄은 회사명, 2번 줄은 직무명으로 둡니다. reference.required, preferred, documents에는 원문 줄 번호 목록을 넣습니다. 평가 라벨과 manual은 모델에 전송되지 않습니다.
3. 모델 실행 전에 data/baseline_a_rubric.json에 공고별 평가 기준을 정합니다. items의 공고 번호별 값은 [마감일 줄 번호, 대표 자격요건 줄 번호, 직접 근거로 인정할 이력서 항목 번호 목록]입니다. 빈 근거 목록은 충족을 단정할 수 없는 조건입니다. minimum_fail에는 최소 경력 미달이 명백한 공고 번호를 문자열로 넣습니다.
4. MODELS에 지정된 로컬 모델 6종을 준비하고 다음 순서로 실행합니다. 이미 저장한 응답은 실패를 포함해 덮어쓰지 않습니다. 실행 중단 후 동일 명령으로 미실행 건만 이어갑니다.

~~~powershell
.\.venv\Scripts\python.exe -X utf8 src/baseline_a.py
.\.venv\Scripts\python.exe -X utf8 -m src.score_baseline
~~~

data/baseline_a/manifest.json에 모델 식별값, 프롬프트 해시, 공통 설정을 저장합니다. 모델별 파일의 raw는 Ollama가 반환한 응답 본문입니다. 원문과 토큰 정보가 포함될 수 있어 공유하지 않습니다. scores.json에는 공고별 사후 채점과 합계가 있습니다. 형식 오류와 길이 초과는 지원 판단으로 세지 않고 전체 추출 점수에서 해당 공고의 정답을 누락으로 집계합니다. 일부 항목만 평가한 결과를 전체 채용 적합도나 실제 지원 의향으로 해석하지 않습니다.

## 평가 방법

검증용 공고와 최종 평가용 공고를 분리합니다. 같은 공고와 모델을 유지한 채 이력서 순서를 바꾸거나 특정 경험을 제거해 판정이 근거에 따라 달라지는지 봅니다. 저장한 모델 응답을 다시 사용하면 Python 검증 규칙의 영향도 따로 확인할 수 있습니다. 조건별 판정이 바뀐 건수와 실제 정답률은 구분해 해석합니다.
