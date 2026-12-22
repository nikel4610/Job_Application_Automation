"""Opt-in local model controls. Run from the repository with python -m experiments.profile_controls."""
import json

from src import analyze_posting as app

TASK = {"text": "가상회사\n모델 개발자\n자격요건\n• TensorFlow 또는 PyTorch 기반 딥러닝 모델 개발 실무 경험\n상시채용"}
CASES = {
    "tensorflow": ("experience", "TensorFlow 기반 이미지 분류 딥러닝 모델을 직접 개발하고 운영했다.", True),
    "pytorch": ("experience", "PyTorch 기반 딥러닝 예측 모델을 직접 개발해 서비스에 배포했다.", True),
    "course": ("training", "TensorFlow와 딥러닝 강의 수료, 실습 과제 수행", False),
    "analysis": ("experience", "Python으로 판매 데이터를 정제하고 집계했다.", False),
    "unrelated": ("experience", "행사 일정 조율 및 고객 문의 응대", False),
}


def run_controls():
    failures = []
    for label, (section, text, expected) in CASES.items():
        profiles = {role: {section: [{"text": text, "pages": [1]}]} for role in app.ROLES}
        path = app.analyze(TASK, profiles, app.DATA / "experiments/profile_controls" / label)
        report = json.loads(path.read_text(encoding="utf8"))
        rows = [t for t in report["evidence"]["conditions"].values()
                if t["group"] == "required" and t["line"] == 4]
        ok = bool(rows) and (all(t["final"] == "충족" for t in rows) == expected)
        print(label, path.name, [t["final"] for t in rows], ok, flush=True)
        if not ok:
            failures.append(label)
    return failures


if __name__ == "__main__":
    errors = run_controls()
    if errors:
        raise SystemExit(f"Failed: {errors}")
