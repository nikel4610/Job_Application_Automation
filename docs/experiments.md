# 모델 평가와 검색 실험

명령은 [저장소 루트](../README.md)에서 실행합니다.

## 공개 공고 링크 검색 실험

검색어를 `data/experiments/job_search/terms.txt`에 한 줄씩 작성합니다. 검색어는 외부 검색엔진에 전달되므로 공개 가능한 정보만 넣습니다. 아래 명령은 별도 의존성을 설치하고 [검색 실험](../experiments/search_probe.py)을 실행합니다.

~~~powershell
.\.venv\Scripts\python.exe -m pip install --target data/experiments/job_search/packages ddgs==9.16.1
.\.venv\Scripts\python.exe -m experiments.search_probe sample_run yahoo,mojeek
~~~

결과는 `data/experiments/job_search/sample_run.jsonl`에 저장됩니다. 기존 파일을 보호하기 위해 재실행할 때는 다른 이름을 지정합니다. 실제 공고, 이력서, 검색어, 판정 결과는 모두 Git에서 제외한 `data/`에서 관리합니다.

## 가상 이력서 대조

가상 자료만 쓰는 단위 테스트와 별개로 Ollama가 실행 중일 때 아래 명령으로 가상 이력서 5건을 실제 모델에 입력할 수 있습니다. 각 결과는 data/experiments/profile_controls에 보관합니다.

~~~powershell
.\.venv\Scripts\python.exe -X utf8 -m experiments.profile_controls
~~~

## 실험 A · 보정 없는 단일 호출 비교

[실행기](../experiments/baseline_a.py)는 공고 1건과 같은 사람의 두 이력서 전체를 한 요청에 담습니다. 공고는 줄 번호, 이력서는 버전 A와 B에 이어지는 1~48번을 붙입니다. 각 버전은 24개 항목이어야 합니다. 조건 분류, 경력 계산, 근거 추천, 재검토, 등급 변경을 실행하지 않습니다. 공통 JSON 형식 제약은 적용합니다.

1. data/evaluation_split.json의 validation에는 서로 다른 공고 12건의 id를 지정합니다. development는 번호 목록, holdout은 id를 가진 객체 목록입니다. 세 집합이 겹치지 않아야 합니다.
2. 각 data/postings/{id}.json의 text에 공고를 넣습니다. 1번 줄은 회사명, 2번 줄은 직무명으로 둡니다. reference.required, preferred, documents에는 원문 줄 번호 목록을 넣습니다. 평가 라벨과 manual은 모델에 전송되지 않습니다.
3. 모델 실행 전에 data/experiments/single_pass_rubric.json에 공고별 평가 기준을 정합니다. items의 공고 번호별 값은 [마감일 줄 번호, 대표 자격요건 줄 번호, 직접 근거로 인정할 이력서 항목 번호 목록]입니다. 빈 근거 목록은 충족을 단정할 수 없는 조건입니다. minimum_fail에는 최소 경력 미달이 명백한 공고 번호를 문자열로 넣습니다.
4. MODELS에 지정된 로컬 모델 6종을 준비하고 다음 순서로 실행합니다. 이미 저장한 응답은 실패를 포함해 덮어쓰지 않습니다. 실행 중단 후 동일 명령으로 미실행 건만 이어갑니다.

~~~powershell
.\.venv\Scripts\python.exe -X utf8 -m experiments.baseline_a
.\.venv\Scripts\python.exe -X utf8 -m experiments.score_baseline
~~~

data/experiments/single_pass/manifest.json에 모델 식별값, 프롬프트 해시, 공통 설정을 저장합니다. 모델별 파일의 raw는 Ollama가 반환한 응답 본문입니다. 원문과 토큰 정보가 포함될 수 있어 공유하지 않습니다. scores.json에는 공고별 사후 채점과 합계가 있습니다. 형식 오류와 길이 초과는 지원 판단으로 세지 않고 전체 추출 점수에서 해당 공고의 정답을 누락으로 집계합니다. 일부 항목만 평가한 결과를 전체 채용 적합도나 실제 지원 의향으로 해석하지 않습니다.

## 평가 방법

검증용 공고와 최종 평가용 공고를 분리합니다. 같은 공고와 모델을 유지한 채 이력서 순서를 바꾸거나 특정 경험을 제거해 판정이 근거에 따라 달라지는지 봅니다. 저장한 모델 응답을 다시 사용하면 Python 검증 규칙의 영향도 따로 확인할 수 있습니다. 조건별 판정이 바뀐 건수와 실제 정답률은 구분해 해석합니다.

## 추가 실험

| 모듈 | 목적 |
| --- | --- |
| [resume_order](../experiments/resume_order.py) · [score_resume_order](../experiments/score_resume_order.py) | 이력서 순서와 경험 유무를 바꾼 대조 실험과 채점 |
| [stage_comparison](../experiments/stage_comparison.py) · [score_stages](../experiments/score_stages.py) | 같은 검증 표본에서 분석 단계별 결과 비교 |
| [replay_context](../experiments/replay_context.py) | 저장한 응답으로 근거 판정 재검증 |

각 모듈은 `python -m experiments.모듈명`으로 실행합니다. 이전 실험용 입력과 저장 응답이 필요한 모듈은 새로 복제한 저장소에서 바로 실행할 수 없습니다. 입력이나 코드가 달라 기존 실행 기록과 일치하지 않으면 실험을 중단할 수 있습니다.
