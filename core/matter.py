"""Matter_Setup से matter — टेस्ट और बैच दोनों में यही एक फ़ंक्शन (कोई हार्डकोड matter नहीं)।"""
import config
from core import sheets, textutil


def load(book, journal: str, month: str | None = None) -> tuple[str, str]:
    """(html, topic_hint)। {MONTH} बदलता है; असली HTML जस का तस, सादा टेक्स्ट लाइन-ब्रेक/लिंक के साथ HTML।"""
    month = month or config.month_label()
    now_key = config.now_ist()[:7]  # 2026-11
    rows = [r for r in sheets.records(book, config.TAB_MATTER)
            if str(r.get("Journal_Category", "")).strip().upper() == journal]
    if not rows:
        raise RuntimeError(f"{journal}: Matter_Setup में पंक्ति नहीं")

    def is_this_month(r):
        v = str(r.get("Issue_Month", "")).strip()
        return v.startswith(now_key) or v.lower() == month.lower()

    row = next((r for r in rows if is_this_month(r)), rows[0])
    raw = str(row.get("Paste_Draft_Matter_Here", ""))
    if not raw.strip() or raw.strip().startswith("[Paste"):
        raise RuntimeError(f"{journal}: matter अभी paste नहीं हुआ")
    return textutil.to_html(raw.replace("{MONTH}", month)), str(row.get("Subject_Topic_Hint", ""))
