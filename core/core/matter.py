"""Matter_Setup से रंगीन HTML matter। HTML जस का तस; सिर्फ़ {MONTH} बदलता है।"""
from datetime import datetime

import config
from core import sheets


def load(book, journal: str, month: str | None = None) -> tuple[str, str]:
    month = month or config.month_label()
    now_key = datetime.now(config.TZ).strftime("%Y-%m")
    rows = [r for r in sheets.records(book, config.TAB_MATTER)
            if str(r.get("Journal_Category", "")).strip().upper() == journal]
    if not rows:
        raise RuntimeError(f"{journal}: Matter_Setup में पंक्ति नहीं")
    row = next((r for r in rows if str(r.get("Issue_Month", "")).startswith(now_key)), rows[0])
    html = str(row.get("Paste_Draft_Matter_Here", ""))
    if not html.strip() or html.strip().startswith("[Paste"):
        raise RuntimeError(f"{journal}: matter अभी paste नहीं हुआ")
    return html.replace("{MONTH}", month), str(row.get("Subject_Topic_Hint", ""))
