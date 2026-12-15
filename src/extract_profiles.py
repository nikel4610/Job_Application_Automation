"""Build local profiles from reviewed, 1-based inclusive PDF line ranges."""
import hashlib
import io
import json
from pathlib import Path
import re

import pypdf

DATA = Path(__file__).resolve().parents[1] / "data"
CONTACT = re.compile(r"@|https?://|www\.|01[016789][- .]?\d{3,4}[- .]?\d{4}|\d{6}-\d{7}|\ufffd", re.I)


def extract(pages, spec):
    profile = {}
    for section, entries in spec["sections"].items():
        profile[section] = []
        for spans in entries:
            parts = []
            for page, start, end in spans:
                if not (1 <= page <= len(pages) and 1 <= start <= end <= len(pages[page-1])):
                    raise ValueError(f"Check source range in {section}")
                parts.extend(pages[page-1][start-1:end])
            text = " ".join(" ".join(parts).split())
            for old, new in spec["replace"].items():
                text = text.replace(old, new)
            if not text.strip() or CONTACT.search(text):
                raise ValueError(f"Check empty text, contact or decoding in {section}")
            profile[section].append({"pages": sorted({s[0] for s in spans}), "text": text})
    return profile


def read_resume(raw, spec):
    if hashlib.sha256(raw).hexdigest() != spec["sha256"]:
        raise ValueError("PDF changed or swapped. Review source ranges before reprocessing.")
    pages = [p.extract_text().splitlines() for p in pypdf.PdfReader(io.BytesIO(raw)).pages]
    return extract(pages, spec)


def main():
    config = json.loads((DATA / "selection.json").read_text(encoding="utf-8"))
    if config["pypdf"] != pypdf.__version__:
        raise ValueError("Review extraction ranges for this pypdf version")
    profiles = {}
    for role in ("automation", "data_engineer"):
        raw = (DATA / "resumes" / f"{role}.pdf").read_bytes()
        profiles[role] = read_resume(raw, config[role])
    target = DATA / "profiles" / "resumes.json"
    target.parent.mkdir(exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(profiles, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(target)
    print(f"Saved {len(profiles)} local profiles")


if __name__ == "__main__":
    main()
