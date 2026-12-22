# 이력서 프로필 준비

명령은 [저장소 루트](../README.md)에서 실행합니다.

## 원문 근거를 남기는 방법

[추출 코드](../src/extract_profiles.py)는 사람이 지정한 페이지와 줄 범위를 읽습니다. 예를 들어 프로젝트 설명이 두 페이지에 걸쳐 있으면 두 구간을 한 항목으로 합치고, 원문을 다시 확인할 수 있도록 양쪽 페이지 번호를 남깁니다.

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

## 기본 프로필과 확장 프로필

기본 실행은 검토한 확장 프로필인 `data/profile-v2/profile.json`의 `profiles`와 `experience_map`을 사용합니다. 기존 `--profile-v2`와 `--profile extended`도 같습니다. PDF 추출기로 확장 프로필을 자동 생성하지 않으므로 별도로 준비해야 합니다. 비교 실험에서는 `python src/analyze_posting.py 123 --profile basic`으로 `data/profiles/resumes.json`과 `data/selection.json`을 사용합니다. 선택한 프로필이 없거나 두 PDF 중 하나라도 기록된 버전과 다르면 분석을 중단합니다.

새 결과의 `profile.kind`는 사용한 프로필 종류이고 `profile.input_sha256`은 분석에 사용한 프로필과 경험 연결 정보의 해시입니다. `profile.resume_sha256`에는 `automation`과 `data_engineer`의 원본 PDF 해시를 각각 기록합니다. 이력서가 같아도 추가 근거가 달라지면 입력 해시가 달라집니다.

확장 프로필의 `pdf`에는 역할별 `sha256`을, `profiles`에는 검토한 항목을, `experience_map`에는 경험 연결 정보를 넣습니다. 학력은 각 문서의 `education` 항목에 둡니다.

[검토 코드](../src/analysis/review_policy.py)는 연동과 장애 대응처럼 한 경험에서 확인해야 하는 행동을 구분합니다. 경험 매핑의 키는 항목 텍스트의 UTF-8 SHA-256입니다. 값은 같은 프로젝트에 동일한 식별자를 부여한 구간 목록입니다. 각 구간은 `start`(0부터 시작), `end`(끝 제외), `experience`(프로젝트 식별자)로 구성합니다. 학력처럼 수행 경험이 아닌 항목은 빈 배열을 사용합니다.

기본 프로필에서는 `data/profiles/experience_map.json`을 선택적으로 제공합니다. 이 파일이 없으면 항목별로 다른 식별자를 사용합니다. 한 문장에 여러 경험이 섞인 경우 직접 확인해야 합니다.
