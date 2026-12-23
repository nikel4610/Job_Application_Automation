# 수집·분석·지원 관리

명령은 [저장소 루트](../README.md)에서 실행합니다.

## 공고 목록 조회와 본문 가져오기

가상환경에서 `python -m pip install -r requirements.txt`를 실행합니다. 원티드와 잡코리아의 화면 필터에는 로컬 Chrome이 필요합니다. 검색 조건은 Git에서 제외된 data/search_config.json에 둡니다. job_codes(사람인 직무 코드 배열), region(지역 대분류), job_type(단일 고용형태), max_years(허용 최소 경력의 상한), wanted_url(원티드 직무 목록의 필터 적용 주소), wanted_filters(경력 외 화면에서 확인할 지역·고용형태·직무 버튼 문구 배열), jobkorea(상위 직무 parent, 직무 배열 roles, 지역 region, 고용형태 employment)를 사용합니다. 잡코리아의 parent와 roles 원소, region은 문자열입니다.

~~~powershell
.\.venv\Scripts\python.exe -m src.collect_postings --discover data/search_config.json
.\.venv\Scripts\python.exe -m src.collect_postings --discover data/search_config.json --sites saramin --details 1
~~~

- 사람인은 환경 변수 `SARAMIN_ACCESS_KEY`에 승인 키가 있으면 [공식 API](https://oapi.saramin.co.kr/guide/job-search)를 우선 사용합니다. 키가 없거나 요청이 실패하면 사이트 직무별 최신순 일반 목록을 확인합니다. API 오류는 api_error에 유형만 남깁니다. 웹과 API는 경력 필터 적용 시점이 달라 순위가 다를 수 있습니다.
- 잡코리아는 직무별 검색에서 직무·경력·지역·고용형태를 선택하고 추천순을 확인합니다. 원티드는 설정한 필터 문구와 신입부터 경력 상한까지의 범위, 인기순 표시를 확인합니다. 접근 제한 또는 화면 구조 변경은 error로 남깁니다. 보안문자를 자동 처리하지 않습니다.
- 각 목록은 처음 30개 이내로 확인합니다. data/discovery의 searches에서 사이트별 조회 시각과 상태를, items에서 플랫폼·번호별 원문 링크와 검색 순위를 확인합니다. needs_body는 본문 확인 전입니다. --details는 새 사람인 상세 페이지의 최대 조회 수이며 기본값은 0입니다. 실제 근무지·고용형태와 이미지 내용은 원문에서 확인합니다. 일부 사이트가 실패해도 나머지 결과를 저장하고 종료 코드 1을 반환합니다.

저장한 원문도 별도로 입력할 수 있습니다. data/inbox에 사용 가능한 사람인 PC 상세 HTML(UTF-8)이나 사람인·잡코리아·원티드 개별 공고 JSON을 넣습니다. JSON에는 url, collected_at(시간대 포함 ISO 8601), text를 적습니다. text의 첫 두 줄은 회사와 직무이며 별도 company, role 필드로도 지정할 수 있습니다. 수동 입력 시각을 생략하면 가져온 시각을 사용합니다. HTML 옆에 같은 이름의 JSON이 있으면 원문 주소와 시각을 가져옵니다. 없으면 공고 번호로 기본 주소를 만들고 파일 수정 시각을 사용하므로 실제 수집 시각과 다를 수 있습니다.

~~~powershell
.\.venv\Scripts\python.exe -m src.collect_postings --import-files data/inbox
.\.venv\Scripts\python.exe src/analyze_posting.py 123 --platform saramin
~~~

정제본은 data/collected/플랫폼/번호.json, 분석 결과는 data/results/플랫폼/번호/에 저장합니다. 공고 분석에는 [프로필 준비](profiles.md)가 필요합니다. 기본 명령은 확장 프로필을 사용합니다. 기존 data/postings 입력도 그대로 사용할 수 있습니다. 같은 플랫폼과 번호의 본문이 같으면 duplicate, 다르면 changed로 보고하고 기존 파일을 유지합니다. 회사와 직무가 같은 다른 번호는 possible_reposts로 표시하고 각각 보존합니다. 비교 범위는 data/collected입니다. 이미지 내용은 직접 확인합니다. 오래된 변경본(stale)이나 오류(error)가 하나라도 있으면 나머지 파일 처리 후 종료 코드 1을 반환합니다.

## 로컬 공고·지원 관리

공고 본문을 가져오면 data/jobs.sqlite3에 자동 등록됩니다. data/collected의 첫 파일은 보존하고, 새 본문은 DB에 다음 버전으로 저장합니다. 수정 후에는 새 분석 결과가 나올 때까지 이전 추천을 숨깁니다. 기존 정제본과 플랫폼별 분석 JSON을 처음 등록하거나 누락분을 채울 때 sync를 사용합니다. 지원 이력과 수정본을 보존하려면 DB도 함께 보관하세요.

~~~powershell
.\.venv\Scripts\python.exe -X utf8 -m src.job_store sync
.\.venv\Scripts\python.exe -X utf8 -m src.job_store list
.\.venv\Scripts\python.exe -X utf8 -m src.job_store recommend
.\.venv\Scripts\python.exe -X utf8 -m src.job_store history saramin 123
.\.venv\Scripts\python.exe -X utf8 -m src.job_store set saramin 123 "지원 완료"
~~~

- list는 등록된 전체 공고를, recommend는 현재 버전의 마지막 확장 프로필 분석이 지원 또는 검토 후 지원인 후보를 표시합니다. history에는 버전별 본문, 분석 결과와 원본 결과 파일명, 상태 변경 시각이 남습니다. 플랫폼 구분이 없는 이전 실험 결과는 포함하지 않습니다.
- set은 로컬 기록만 바꿉니다. 미검토, 검토 중, 지원 예정, 지원 완료, 서류 합격, 면접, 최종 결과 중 선택합니다. 지원 완료부터는 추천과 분석을 중지합니다. 잘못 기록한 단계는 set으로 정정합니다.
- 마감과 접수 중은 지원 단계와 별개입니다. 한국 시간 기준으로 원문에 명시된 마감일 YYYY.MM.DD HH:MM 또는 공고 번호가 확인된 사람인 종료 표시를 사용합니다. 상시채용과 접근 실패만으로 마감 처리하지 않습니다. 이미 등록한 공고는 새 원문을 가져오거나 set으로 상태를 갱신합니다. 자동 재방문은 실행하지 않습니다.

## 기존 실험용 입력으로 공고 한 건 분석

Ollama에 qwen3.5:9b를 준비하고 아래 형식의 입력을 data/postings/123.json에 UTF-8로 저장합니다. text는 줄바꿈으로 나눕니다.

~~~json
{"url":"https://example.org/123","text":"가상상사\n데이터 담당자\n필수 요건\n• SQL 활용\n우대 요건\n• 대시보드 개발\n상시 채용","reference":{"required":[4],"preferred":[6]},"manual":{"decision":"지원 의향 있음","resume":"data_engineer","reason":"SQL 경험"}}
~~~

~~~powershell
.\.venv\Scripts\python.exe src/analyze_posting.py 123
~~~

선택 입력인 reference(1부터 시작하는 정답 줄 번호)와 manual(본인 판단)은 모델에 보내지 않습니다. 이력서 키는 automation 또는 data_engineer입니다. 결과는 data/results/123/ 아래에 실행별로 저장됩니다. elapsed_seconds는 로딩을 포함한 로컬 요청 시간이고 ollama의 duration 값은 나노초입니다. 실행 후 모델을 내리도록 요청합니다.

[분석 코드](../src/analyze_posting.py)는 공고 추출, 동일인의 경력 근거 탐색, 판정 재검토와 이력서 추천 순으로 같은 로컬 모델을 세 번 호출합니다. 본문이 완전히 같은 경력은 한 번만 평가하고 각 PDF의 페이지를 함께 남깁니다. stages에는 호출별 시간과 Ollama 지표가 저장됩니다.

- raw_extraction과 raw_review에서 첫 추출과 모델 재검토 결과를 볼 수 있습니다. prediction은 Python 검사를 거친 결과이고 comparison은 평가 기준과의 차이입니다.
- evidence.conditions에서 조건별 원문과 판정 변화를 확인합니다. model_ids는 모델이 처음 고른 번호, ids는 재검토에 사용한 근거 번호입니다. 최대 3개이며 빈 목록은 근거가 없다는 뜻입니다. evidence.references에서 각 번호의 이력서 원문과 페이지를 확인하세요. 이전 단일 근거 파일은 id를 사용합니다.
- logic은 선택 조건(OR), 동시 조건(AND), 예시(EXAMPLE), 기간(DURATION) 등을 나타냅니다. 총 경력을 관련 경력으로 환산하지 않습니다. 복합 문장의 구조나 수행 범위를 완전히 판별하지 못할 수 있습니다.
- final은 조건 판정이고 review_needed와 flags는 별도 확인 여부와 이유입니다. 복수 근거는 각각의 업무 맥락을 확인해야 합니다. missing_terms는 원문에 없는 표현을 보여 주며 누락 단어 수로 등급을 정하지 않습니다.
- evidence.submission에는 필수 문구와 제출 관련 문맥, 모델이 놓친 줄과 추가 검토할 줄을 남깁니다. 조건부 제출, 부정 표현, 동의어는 사람이 원문에서 확인해야 합니다.

추천 문서와 두 이력서의 소개 문구를 대조할 수 있습니다. 검토 전 모델 응답은 별도로 보관합니다.

### 근거를 확인하는 기준

[검토 정책](../src/analysis/review_policy.py)은 공고 상단에 여러 줄로 표시된 학력 조건을 읽고 `prediction.education_checks`에 원문 위치와 판정을 남깁니다. 학위 정보가 없거나 전공·예외 조건을 더 확인해야 하면 검토 대상으로 표시합니다. 학력무관은 제한에서 제외합니다.

[수행 근거 검사](../src/analysis/evidence_checks.py)는 어학 시험 성적과 외국어 업무 경험을 구분합니다. 검색 증강 생성(RAG)의 경우 모델 출력 검수만으로 검색 성능 개선을 인정하지 않습니다. 규칙이 인식하지 못한 동의어나 복합 조건은 원문과 대조해야 합니다.

- prediction.review_queue의 필수 확인과 참고를 먼저 봅니다. 세부 근거의 priority가 확인 완료여도 실제 수행 사실을 보증하지 않습니다. review_needed는 우선 확인이 필요한 항목에만 설정합니다. 검토용 내부 기록은 flags에 남습니다.
- raw_review.decision은 모델 의견입니다. prediction.decision은 최소 경력·예외와 근거 부족을 반영한 검토 의견입니다. 지원과 제출은 자동으로 진행하지 않습니다.
- data/evaluation_split.json에 holdout 배열을 두고 각 항목의 id에 공고 번호 문자열을 넣으면 분석 명령에서 해당 번호를 차단합니다. 평가용 입력과 정답은 Git에 올리지 않습니다.
- 모델이 조건을 하나도 반환하지 않으면 주요업무와 담당업무 아래의 글머리표만 복원합니다. 결과에 extraction_fallback이 있으면 자격요건을 원문에서 확인하세요.

## 로컬 예약 실행

Windows에서 프로젝트 전용 Node 24.24.0과 n8n 2.50.17을 사용합니다. 시스템 Node는 변경하지 않습니다. 아래 설치와 등록은 새 환경에서 한 번만 진행합니다. 수집 설정, 확장 프로필, Ollama 모델이 먼저 필요합니다.

~~~powershell
npm.cmd install --prefix data/node-runtime node-win-x64@24.24.0
$env:Path="$PWD\data\node-runtime\node_modules\node-win-x64\bin;$env:Path"
node "$env:ProgramFiles\nodejs\node_modules\npm\bin\npm-cli.js" install --prefix data/n8n-runtime n8n@2.50.17 --legacy-peer-deps
$env:N8N_USER_FOLDER="$PWD\data\n8n-home"
$cli='data/n8n-runtime/node_modules/n8n/bin/n8n'
node $cli import:workflow --input=daily-workflow.json
node $cli publish:workflow --id=DailyJobsLocal01
~~~

작업 스케줄러에서 현재 사용자 로그인 시 JobApplicationDailyLocal을 실행합니다. 로그인한 사용자 권한으로만 실행하고 실행 시간 제한을 해제합니다. 시작 위치는 저장소 루트, 실행 프로그램은 프로젝트의 `.venv\Scripts\pythonw.exe` 절대 경로, 인수는 `-X utf8 -m src.start_background`입니다. 이 프로그램이 start-daily.ps1을 콘솔 없이 실행합니다. 별도 서버를 중복 실행하지 않습니다.

- FastAPI는 127.0.0.1:18761, n8n은 127.0.0.1:18762에서 동작합니다. 오전 10시부터 23시 30분까지 매 30분과 n8n 시작 시 실행 상태를 확인합니다. 그날 작업이 완료되면 공고를 새로 수집하지 않습니다.
- /daily/collect는 검색과 당일 목록 확정, /daily/next는 한 건 처리, /daily/finish는 목록 저장과 알림을 담당합니다. 각 요청은 POST이며 X-Workflow 헤더 값은 daily입니다. 로컬 단일 워커로 운영합니다.
- data/daily/YYYY-MM-DD.txt에서 결과를 확인합니다. 같은 날짜의 JSON은 진행 기록입니다. 수집 실패는 검색 기록과 n8n 실행 이력에서 확인합니다. 본문 확인이 필요한 공고와 분석 실패는 결과 파일에서 별도로 확인합니다. 연결 종료·시간 초과는 한 번 더 시도하고, 원문 검증 실패나 불완전한 모델 응답은 같은 입력으로 반복하지 않습니다.
- 진행 상황은 로컬 API의 `GET /daily/progress`에서 조회합니다. 서버가 꺼져 있을 때는 저장소에서 `.venv/Scripts/python.exe -m src.daily`로 마지막 저장 상태를 확인합니다. 실시간 검색·본문 수집·분석 단계는 서버에서만 보입니다. 처리율에는 실패와 기존 추천 재확인이 포함되며 추천 수는 분석 완료 중 일부입니다.
- 사람인의 ‘정규직 외’ 공고는 본문에서 직접 정규직을 선택할 수 있는지 확인합니다. 전환 가능만 명시하거나 직무 구분이 모호하면 고용형태 확인으로 남깁니다. 본문이 짧을 때는 업무와 요건이 함께 있는 이미지 대체 문구를 사용합니다. OCR 판독문은 자동 추천에 사용하지 않습니다.
- Ollama에 연결되지 않으면 15초 간격으로 최대 4회 더 확인합니다. 현재 공고의 모델 분석 중 다음 한 건의 상세 본문을 수집합니다. 상세 요청은 하나씩 진행하며 기존 요청 간격을 유지합니다. 하루 한 번 기존 사람인 추천 공고도 원문을 재확인합니다. 변경 없는 공고는 재분석과 신규 추천에서 제외하고, 마감이 확인되면 목록에서 내립니다. 공고가 없거나 추천이 없어도 완료 알림을 요청합니다. Windows 알림 설정에 따라 배너가 보이지 않을 수 있습니다.
- 옵시디언의 채용공고 목록은 현재 유효한 사람인 추천을 공고 번호별로 한 번씩 마감 순으로 표시합니다. 직무명이 원문 링크입니다. 마감 시각 경과, 명시적 마감, 지원 완료 이후 상태는 제외합니다. 조회 실패를 마감으로 간주하지 않습니다. 이전 날짜의 상세 기록과 DB 이력은 보존합니다.
