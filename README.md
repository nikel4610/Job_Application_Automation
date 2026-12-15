# 채용공고 분석 및 지원 관리 자동화

채용공고를 읽을 때마다 필수 조건과 우대사항을 나누고, 두 이력서에서 각 조건을 뒷받침할 경험을 찾아야 합니다. 이 프로젝트는 그 과정을 자동화해 **어떤 이력서를 선택할지, 어떤 조건을 직접 확인해야 할지** 판단하는 데 필요한 근거를 제공하는 것이 목표입니다.

현재는 **이력서 PDF 두 개에서 검토한 구간을 추출하고 출처 페이지와 함께 JSON으로 저장하는 단계**까지 구현했습니다. 공고 분석과 이력서 추천은 다음 단계입니다.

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

테스트 4개가 구간 결합과 문자열 치환, 연락처 패턴 감지, 잘못된 줄 범위, 원본 변경 감지를 확인합니다.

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

## 다음 단계와 평가 계획

1. 실제 공고 한 건을 직접 검토해 필수·우대 조건, 지원 판단과 이유, 선택한 이력서, 검토 시간을 먼저 기록합니다.
2. Qwen3.5 9B로 같은 공고를 분석하고 조건별로 이력서 근거를 연결합니다. 근거가 부족하면 ‘확인 필요’로 표시합니다.
3. 동일한 평가 자료로 모델별 필수 조건 누락, 근거 없는 추천, 처리 시간과 검토·수정 시간을 비교합니다. 외부 API 비교에는 별도의 비식별 자료만 사용합니다.
4. 수집처별 이용 조건을 확인하고 n8n으로 예약 실행, 결과 저장과 알림을 연결합니다. 지원 여부 결정과 실제 제출은 사용자가 직접 합니다.
