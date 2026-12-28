"""Conservative checks on cited evidence only. Never promote a model grade."""

import re

LANGUAGES = ("영어|영문|잉글리시", "일본어|일어(?!나)", "중국어|중문", "독일어", "프랑스어", "스페인어")
CHANNELS = ("회의|미팅", "이?메일|서신", "협상", "발표|프레젠테이션", "통역", "번역", "상담")
SPEECH = "회화|커뮤니케이션|소통|대화|의사소통|비즈니스|구사|말하기"
SCORES = ("NL", "NM", "NH", "IL", "IM", "IM1", "IM2", "IM3", "IH", "AL")


# A different data source or a general analysis project cannot substantiate
# hands-on experience in a named domain.
DOMAINS = (
    (r"신용\s*평가\s*(?:모형|모델)", r"신용\s*평가|신용\s*스코어|credit scoring", "신용평가 모형"),
    (r"음성\s*데이터.*처리.*경험", r"(?:음성|오디오|speech|audio)\s*(?:데이터|코퍼스|신호|data|corpus)", "음성 데이터 처리"),
    (r"여신.*심사.*경험", r"여신|대출\s*심사|fraud|부정\s*거래", "여신 심사·사기 탐지"),
    (r"온톨로지.*지식\s*그래프", r"온톨로지|지식\s*그래프|ontology|knowledge graph", "온톨로지"),
    (r"신약\s*개발.*연구.*경력", r"신약\s*개발|의약품\s*개발", "신약개발 연구"),
)


def missing_domain(part, texts):
    for pattern, evidence, label in DOMAINS:
        if re.search(pattern, part, re.I) and not any(re.search(evidence, t, re.I) for t in texts):
            return label


# Domain and performed action must occur in one experience, not just in a job title.
WORK_SCOPE = (
    (r"(?:유튜브|동?영상)\s*(?:영상\s*)?(?:제작|편집)", r"유튜브|동영상|영상\s*(?:콘텐츠|제작|편집)",
     r"제작|편집", "영상 제작"),
    (r"게임|미디어아트|언리얼|유니티", r"게임|미디어아트|Unity|Unreal", r"개발|제작|구현|활용", "게임 개발"),
    (r"멀티뷰|관절 (?:추론|각도)|키포인트|역운동학|3D 복원", r"멀티뷰|키포인트|관절|3D 복원|triangulation", r"추론|복원|개발|추정", "자세 추정·3D 복원"),
    (r"AIoT|기출시|기기 대상|앱.{0,8}검증|SW 검증업무", r"앱|기기|AIoT|모바일|소프트웨어", r"시험|검증|테스트|QA", "앱·기기 검증"),
    (r"자산관리|임대차|근무환경|월 고정비|인테리어|자산 관리", r"자산관리|자산 관리|임대차|근무환경|고정비|인테리어", r"운영|구매|관리|계약|기획|분석", "총무·자산 관리"),
    (r"영업|신규 고객|파트너사|제품 홍보", r"영업|신규 고객|파트너사|제품 홍보", r"발굴|영입|영업|관리|제안|홍보", "영업"),
    (r"자동차 분야|Automotive SPICE|ISO 26262", r"자동차|차량|ASPICE|ISO 26262", r"지원|프로세스|구축|적용|검증", "차량 개발 프로세스"),
    (r"\bISP\b|ISMP|지능정보화|IT컨설팅", r"\bISP\b|ISMP|지능정보화|IT컨설팅", r"수행|수립|기획|컨설팅", "정보화 계획"),
    (r"Salesforce|CRM 구축", r"Salesforce|CRM", r"구축|연동|개발|관리", "CRM"),
    (r"프로젝트 관리|개발 PM|Project Manager", r"\bPM\b|프로젝트 관리|일정 관리", r"담당|관리|수행", "프로젝트 관리"),
    (r"프로젝트.*(?:일정 관리|진행 상황)|요구사항 정리.*산출물", r"프로젝트|고객", r"일정 관리|산출물|진행 상황", "프로젝트 조율"),
    (r"제안서.*(?:기획서|보고서)|기획서.*작성", r"기획서|제안서|보고서", r"작성|제작|기획", "제안·기획 문서"),
    (r"의료기기.*영상 처리", r"의료|MRI|CT 영상", r"연구|전처리|분할|변환", "의료영상"),
    (r"인허가|장비 연동·제어", r"인허가|장비 연동|장비 제어", r"작성|구현|연동|개발", "의료기기 인허가·제어"),
)


def work_gap(task, projects):
    if task.get("section_label"):
        return "업무 소제목은 수행 근거에서 제외"
    text = task.get("context", task.get("quote", task["part"]))
    if task["group"] == "duties":
        for pattern, action, label in (
            (r"신호\s*처리", "처리|알고리즘|연구", "신호 처리"),
            (r"장비 측정|측정 장비", "분석|검증", "장비 측정"),
            (r"수치 해석", "평가|실험|분석", "수치 해석"),
            (r"Windows GUI", "구현|개발", "Windows GUI"),
        ):
            if re.search(pattern, task["part"], re.I) and not any(
                re.search(pattern, p, re.I) and re.search(action, p, re.I) for p in projects
            ):
                task["work_scope"] = label
                return label + " 수행 근거 확인 필요"
    for subject, target, action, label in WORK_SCOPE:
        if label == "영업" and re.search(r"파트너사.{0,6}기술 협업", text) and "영업" not in text:
            continue
        if label == "영업" and re.search(r"영업.*(?:관심|업무\s*자동화)", text):
            if not re.search(r"영업\s*(?:경력|경험|실무|담당|수행)|신규 고객|파트너사|제품 홍보", text):
                continue
        if label == "총무·자산 관리" and re.search(r"(?:PC|IT|전산)\s*(?:장비\s*)?자산", text, re.I):
            if not re.search(r"총무|임대차|근무환경|고정비|인테리어", text):
                subject = target = r"(?:PC|IT|전산)\s*(?:장비\s*)?자산"
                action, label = "실사|관리|구매", "IT 자산 관리"
        if not re.search(subject, text, re.I):
            continue
        task["work_scope"] = label
        if not any(re.search(target, p, re.I) and re.search(action, p, re.I) for p in projects):
            return label + " 대상과 수행 행동이 같은 경험에서 확인되지 않음"
    if task["group"] == "duties" and task.get("tool_groups") and "EXAMPLE" not in task.get("logic", []):
        if not any(all(any(re.search(r"(?<![a-z])" + re.escape(tool) + r"(?![a-z])", p, re.I)
                           for tool in alternatives) for alternatives in task["tool_groups"]) for p in projects):
            return "명시된 기술을 같은 경험에서 사용한 근거 확인 필요"
    if task["group"] == "duties" and re.search(
            r"대상$|^.{0,12}협업과 성과 창출$|^문제 발견$|^아이디어 제안$|누구의 요구사항이라도|새로운 영역/이슈", text):
        return "업무 대상이나 수행 내용이 불명확해 직접 확인 필요"


def specific_work(part, projects, *, education=()):
    """Require the named subject and activity in the same cited experience."""
    if re.search(r"관심|학습\s*의지|커리어를\s*만들", part):
        return "확인 필요", "지원자의 관심 분야와 의지 직접 확인"
    domain = missing_domain(part, projects)
    if domain:
        return "확인 필요", domain + " 근거 확인"
    for pattern, evidence, label in (
        (r"병역.*해외여행", r"병역|군필|군\s*면제", "병역"),
        (r"병역.*해외여행", r"해외여행.*결격", "병역 및 해외여행 가능 여부"),
        (r"온프렘.*Data Warehouse", r"온프렘|온프레미스|on-prem|data warehouse|데이터\s*웨어하우스", "온프렘 연동 또는 데이터 웨어하우스"),
        (r"누수\s*점검", r"누수|leakage", "데이터 누수 점검"),
        (r"Ablation Study", r"ablation|절제\s*실험|제거\s*실험", "구성 요소 제거 실험"),
        (r"음성\s*데이터", r"(?:음성|오디오|speech|audio)\s*(?:데이터|코퍼스|신호|data|corpus)", "음성 데이터"),
        (r"테스트\s*시나리오.*작성", r"테스트\s*(?:시나리오|케이스)|test case", "테스트 시나리오 작성"),
        (r"컴퓨터\s*공학.*전공", r"컴퓨터\s*공학|전산학|소프트웨어\s*공학", "관련 전공 인정 여부"),
        (r"서버를?\s*개발하고\s*운영", r"(?:백엔드|서버|backend)\s*(?:개발|구현|구축)|서버를\s*개발", "서버 개발·운영"),
        (r"서비스\s*아키텍처.*설계", r"아키텍처|architecture", "서비스 아키텍처 설계"),
        (r"서버\s*이중화", r"이중화|failover", "서버 이중화"),
        (r"IT\s*인프라\s*구축", r"인프라|infrastructure", "IT 인프라"),
        (r"화물차\s*실(?:제)?\s*운전", r"화물차.{0,12}운전\s*(?:가능|경험|수행|담당)", "화물차 실운전"),
        (r"인터뷰\s*(?:역량|경험)", r"인터뷰|고객\s*면담", "인터뷰 수행"),
        (r"실제\s*운전", r"실제\s*운전|운전\s*가능", "실제 운전 가능 여부"),
        (r"복잡한.*(?:로직|규칙).*SQL.*구현", r"(?:로직|규칙).{0,50}SQL.{0,25}구현|SQL.{0,50}(?:로직|규칙).{0,25}구현", "SQL 비즈니스 로직 구현"),
        (r"디자인\s*패턴", r"디자인\s*패턴|design pattern", "디자인 패턴"),
        (r"VPC.*Subnet.*DNS", r"VPC|서브넷|subnet|DNS", "네트워크 기초"),
        (r"Monitoring.*Logging.*Tracing", r"모니터링|로깅|트레이싱|관측성|monitoring|logging|tracing", "모니터링 구축"),
        (r"Jira.*Confluence", r"Jira|Confluence|협업\s*(?:툴|도구)", "협업 도구"),
        (r"Hugging Face", r"Hugging\s*Face|허깅페이스", "모델 플랫폼"),
    ):
        if label == "관련 전공 인정 여부":
            majors = re.findall(r"[가-힣]{1,10}공학", part)
            if any(major + "과" in record for major in majors for record in education):
                continue
        if re.search(pattern, part, re.I) and not any(re.search(evidence, t, re.I) for t in projects):
            return "확인 필요", label + " 근거 확인"
    if re.search(r"신약\s*개발.*연구.*경력", part):
        if not any(re.search(r"신약\s*개발|의약품\s*개발", text) and "연구" in text for text in projects):
            return "확인 필요", "신약개발 연구 경력 근거 확인"
    if re.search(r"관리회계\s*(?:or|또는)\s*ALM", part, re.I):
        if not any(re.search(r"관리회계|(?<![a-z])ALM(?![a-z])", text, re.I) for text in projects):
            return "확인 필요", "관리회계 또는 ALM 업무 근거 확인"
    if re.search(r"또는|혹은|중 하나", re.sub(r"상용\s*또는\s*오픈소스", "", part)):
        return
    rules = (
        (r"분산\s*처리", r"query engine|쿼리\s*엔진", r"튜닝"),
        (r"Airflow", r"최적화"),
        (r"Unreal Engine|언리얼\s*엔진", r"개발|최적화"),
        (r"오픈\s*소스\s*모델", r"수정", r"학습|파인튜닝"),
        (r"\bSTT\b|음성\s*인식|Whisper", r"파인\s*튜닝|미세\s*조정"),
        (r"Splunk", r"구축|운영|유지보수"),
        (r"WEB\s*/\s*WAS|\bWAS\b|Tomcat|WebLogic|JBoss", r"기술\s*지원|운영|장애\s*대응"),
    )
    for rule in rules:
        if all(re.search(pattern, part, re.I) for pattern in rule):
            if not any(all(re.search(pattern, text, re.I) for pattern in rule) for text in projects):
                return "확인 필요", "동일 경험에서 대상 기술과 수행 내용 대조 필요"


def opic_level(text):
    text = text.lower()
    for full, grade in (
        ("intermediate high", "IH"),
        ("advanced low", "AL"),
        ("intermediate mid", "IM"),
        ("intermediate low", "IL"),
    ):
        text = text.replace(full, grade)
    m = re.search(r"(?:opic|오픽).{0,22}?(?<![a-z])(" + "|".join(SCORES) + r")(?![A-Z0-9])", text, re.I)
    return SCORES.index(m[1].upper()) if m else None


def language(part, texts, projects):
    languages = [p for p in LANGUAGES if re.search(p, part)]
    minimum = opic_level(part)
    if minimum is not None and not re.search("또는|혹은", part):
        if not any(
            (level := opic_level(t)) is not None
            and level >= minimum
            and all(re.search(lang, t) for lang in languages)
            for t in texts
        ):
            return "확인 필요", "요구 어학 등급 미확인"
    channels = [p for p in CHANNELS if re.search(p, part)]
    if not languages or not (channels or re.search(SPEECH + "|능통|업무|가능자", part)):
        return None
    matches = []
    for lang in languages:
        # An exam record can support proficiency, but cannot establish a work activity.
        relevant = [
            line
            for text in projects
            for line in re.split(r"[\n.!?]", text)
            if re.search(lang, line) and not re.search(r"없|미수행|예정|않았|계획|준비 중", line)
        ]
        actions = channels or [SPEECH + "|회의|미팅|협상|상담|통역|발표"]
        matches.append(any(all(re.search(a, line) for a in actions) for line in relevant))
    either = re.search(r"또는|혹은|중\s*하나|중\s*1", part)
    if any(matches) if either else all(matches):
        return None
    related = any(
        re.search(lang, t) and not re.search("불가|없음|못함", t) for lang in languages for t in texts
    )
    partial = any(matches) or (related and not channels and "경험" not in part)
    return ("부분 충족" if partial else "확인 필요"), "해당 언어로 소통한 업무 근거 확인"


RETRIEVAL = {
    "RAG": r"(?<![a-z])rag(?![a-z])|검색\s*증강\s*생성|retrieval.augmented.generation",
    "임베딩": r"embedding|임베딩|(?:문장|텍스트|문서)\s*벡터화",
    "벡터 검색": r"vector\s*search|벡터\s*(?:유사도\s*)?검색|코사인\s*유사도\s*검색",
    "LLM API": r"(?:LLM|생성형\s*AI|OpenAI|Claude|GPT|Gemini)\s*API",
}


def retrieval(part, projects):
    requested = [k for k, pattern in RETRIEVAL.items() if re.search(pattern, part, re.I)]
    if not requested or requested == ["LLM API"]:
        return None  # Single API requirements are checked by the integration policy.
    if "프레임워크" in part:
        frameworks = r"langchain|llamaindex|langgraph|haystack|랭체인|프레임워크"
        if not any(
            re.search(frameworks, text, re.I) and re.search("구현|구축|활용|사용|개발", text)
            for text in projects
        ):
            return "확인 필요", "프레임워크 사용 근거 확인"
        return None
    learning = re.search("이해|학습|지식|공부", part)
    improvement = re.search("개선|향상|최적화", part)
    implementation = re.search("구현|구축|개발", part)
    supported, mentioned = [], set()
    for name in requested:
        for text in projects:
            explicit = re.search(RETRIEVAL[name], text, re.I)
            equivalent = name == "RAG" and re.search(
                r"검색.{0,20}(?:문서|결과|근거).{0,35}(?:프롬프트|LLM|모델).{0,30}(?:생성|답변)",
                text,
                re.I,
            )
            if not (explicit or equivalent) or re.search(
                r"경험\s*없|미구현|도입 예정|하지 않았|(?:구현|개발|구축)\s*(?:예정|계획)", text
            ):
                continue
            mentioned.add(name)
            if improvement:
                proof = re.search(
                    r"(?:검색|retrieval|recall|정밀도|재현율|재순위|rerank)"
                    r"(?:\s*(?:@?\d+|결과|의|품질|성능|정확도|속도|효율|지연|시간|정밀도|재현율|을|를|이|가|[.%])){0,8}"
                    r"\s*(?:개선|향상|최적화|높였|올렸)(?!\s*(?:예정|계획|목표))",
                    text,
                    re.I,
                )
            elif implementation:
                proof = equivalent or any(
                    re.search(RETRIEVAL[name], clause, re.I) and re.search("구현|구축|개발|배포", clause)
                    for clause in re.split(r"[\n.!?]", text)
                )
            else:
                proof = equivalent or re.search(
                    "구현|구축|개발|적용|사용|호출|연동|실습|평가|운영|벡터화", text
                )
                if learning:
                    proof = proof or re.search("학습|공부|실습|이해|수강", text)
            if proof:
                supported.append(name)
                break
    # A choice of actions ("understand or study") does not make technologies alternatives.
    positions = [re.search(RETRIEVAL[k], part, re.I) for k in requested]
    names = part[min(m.start() for m in positions) : max(m.end() for m in positions)]
    choice = re.search("또는|혹은", names) or re.search(r"중\s*(?:하나|1개)", part)
    if len(supported) == len(requested) or (choice and supported):
        return None
    missing = ", ".join(k for k in requested if k not in supported)
    return ("부분 충족" if mentioned else "확인 필요"), missing + " 수행 근거 확인"
