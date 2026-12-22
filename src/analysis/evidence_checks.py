"""Conservative checks on cited evidence only. Never promote a model grade."""

import re

LANGUAGES = ("영어|영문|잉글리시", "일본어|일어(?!나)", "중국어|중문", "독일어", "프랑스어", "스페인어")
CHANNELS = ("회의|미팅", "이?메일|서신", "협상", "발표|프레젠테이션", "통역", "번역", "상담")
SPEECH = "회화|커뮤니케이션|소통|대화|의사소통|비즈니스|구사|말하기"
SCORES = ("NL", "NM", "NH", "IL", "IM", "IM1", "IM2", "IM3", "IH", "AL")


def specific_work(part, projects):
    """Require the named subject and activity in the same cited experience."""
    if re.search(r"또는|혹은|중 하나", re.sub(r"상용\s*또는\s*오픈소스", "", part)):
        return
    rules = (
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
