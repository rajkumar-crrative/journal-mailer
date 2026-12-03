"""Safe_Subject_Bank से सब्जेक्ट: {MONTH} भरना, जाँच, रोटेशन।"""
import itertools

import config
from core import safety, sheets

_cycles: dict[str, itertools.cycle] = {}


def _fill(t: str, month: str) -> str:
    return str(t or "").replace("{MONTH_UPPER}", month.upper()).replace("{MONTH}", month).strip()


def _templates(book, journal: str) -> list[str]:
    """शीट से इस जर्नल के सब्जेक्ट। दो लेआउट चलते हैं:
      लंबा: Journal_Category | Safe_Subject_Template | Active
      चौड़ा: IJRPA_Subject_Template | IJRPA_Active | IJARP_Subject_Template | ... (हर जर्नल के अलग कॉलम)
    Active खाली हो तो चालू माना जाता है; सिर्फ़ 'No' लिखा हो तो बंद।"""
    rows = sheets.records(book, config.TAB_SUBJECTS)
    out = []
    for r in rows:
        off = str(r.get("Active", r.get(f"{journal}_Active", "yes"))).strip().lower() == "no"
        if f"{journal}_Subject_Template" in r:                     # चौड़ा
            t = r.get(f"{journal}_Subject_Template", "")
            off = str(r.get(f"{journal}_Active", "")).strip().lower() == "no"
        elif str(r.get("Journal_Category", "")).strip().upper() == journal:   # लंबा
            t = r.get("Safe_Subject_Template", "")
            off = str(r.get("Active", "")).strip().lower() == "no"
        else:
            continue
        if str(t).strip() and not off:
            out.append(str(t))
    return out


def load(book, journal: str, month: str | None = None) -> list[str]:
    """Active + सुरक्षित सब्जेक्ट, महीना भरे हुए।"""
    month = month or config.month_label()
    out = []
    for t in _templates(book, journal):
        subj = _fill(t, month)
        if subj and not safety.subject_problems(subj, journal):
            out.append(subj)
    if not out:
        raise RuntimeError(f"{journal}: कोई सुरक्षित सब्जेक्ट नहीं मिला")
    return out


def next_subject(book, journal: str, month: str | None = None) -> str:
    """हर ड्राफ़्ट पर अगला सब्जेक्ट (round-robin)।"""
    if journal not in _cycles:
        _cycles[journal] = itertools.cycle(load(book, journal, month))
    return next(_cycles[journal])
