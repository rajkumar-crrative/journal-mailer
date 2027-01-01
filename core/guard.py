"""सुरक्षा-रक्षक (Guardian): भेजने से पहले हर ईमेल की जाँच + Hostinger ID को सस्पेंड होने से बचाने की जाँचें।
1) preflight   — syntax / typo-डोमेन / example.com जैसे डोमेन / डोमेन का MX-या-A रिकॉर्ड। गलत ईमेल भेजी ही नहीं जाती, शीट में Invalid हो जाती है।
2) risky_domains — जिस डोमेन की ज़्यादातर ईमेल पहले bounce हुईं, उस पर आगे मेल नहीं।
3) suspension  — Hostinger की "suspended" सूचना Inbox में मिले तो उस ID से भेजना रोको (बार-बार कोशिश से हालत बिगड़ती है)।
कोई जाँच खुद विफल हो (नेटवर्क/IMAP) तो काम नहीं रुकता — सिर्फ़ वह जाँच छोड़ी जाती है।"""
import imaplib
import re
from datetime import datetime, timedelta, timezone
from email import message_from_bytes
from email.utils import parsedate_to_datetime

import config
from core import emailcheck

BIG_FREE = {"gmail.com", "yahoo.com", "yahoo.in", "yahoo.co.in", "outlook.com", "hotmail.com", "live.com", "rediffmail.com", "icloud.com", "proton.me", "protonmail.com"}


def preflight(emails) -> dict:
    """{ईमेल: कारण} सिर्फ़ गलत वालों के लिए। साफ़ ईमेल इसमें नहीं आतीं।"""
    emails = list(emails)
    bad = {}
    for e in emails:
        s = (e or "").strip()
        if not s or not emailcheck.SYNTAX.match(s):
            bad[e] = "ईमेल का रूप गलत"
        elif emailcheck.TYPO_DOMAIN.search(s) or emailcheck.WEIRD.search(s):
            bad[e] = "टाइपो/अजीब अक्षर"
        elif config.is_reserved(s):
            bad[e] = "example/test डोमेन (RFC 2606)"
    if config.PREFLIGHT_MX:
        rest = [e for e in emails if e not in bad]
        try:
            emailcheck.prefetch_domains(rest)
        except Exception:
            pass
        for e in rest:
            d = e.strip().split("@")[-1].lower()
            if not emailcheck._domain_ok(d):
                bad[e] = f"डोमेन {d} का मेल-रिकॉर्ड नहीं (MX/A)"
    return bad


def risky_domains(rows) -> set:
    """rows = शीट की पंक्तियाँ (dict)। जिस डोमेन में Bounced ≥ BOUNCE_DOMAIN_MIN और Bounced/(Bounced+Sent) ≥ BOUNCE_DOMAIN_RATIO।
    बड़े फ़्री डोमेन (gmail आदि) कभी नहीं गिने जाते।"""
    cnt: dict = {}
    for r in rows:
        st = str(r.get("Status", "")).strip().lower()
        if st not in ("bounced", "sent"):
            continue
        d = str(r.get("Email", "")).strip().lower().rsplit("@", 1)[-1]
        if not d or d in BIG_FREE:
            continue
        c = cnt.setdefault(d, [0, 0])
        c[0 if st == "bounced" else 1] += 1
    return {d for d, (b, s) in cnt.items() if b >= config.BOUNCE_DOMAIN_MIN and b / (b + s) >= config.BOUNCE_DOMAIN_RATIO}


SUSP_WORDS = ("suspended", "has been blocked", "sending has been disabled", "sending is disabled")
RESTORE_WORDS = ("restored", "reactivated", "resumed", "lifted", "unsuspended", "re-enabled")


def _hdr(imap, num):
    typ, d = imap.fetch(num, "(BODY.PEEK[HEADER.FIELDS (SUBJECT DATE FROM)])")
    if typ != "OK" or not d or not d[0]:
        return None
    m = message_from_bytes(d[0][1])
    try:
        when = parsedate_to_datetime(m["Date"]).astimezone(timezone.utc)
    except Exception:
        return None
    return str(m.get("Subject", "")), str(m.get("From", "")), when


def suspension_from_headers(items, email: str, now=None, skip_hours=None):
    """items = [(subject, from, when_utc)]। सस्पेंड सूचना (पिछले skip_hours में, और उसके बाद 'restored' नहीं) हो तो वाक्य, वरना None।"""
    now = now or datetime.now(timezone.utc)
    skip_hours = config.SUSPEND_SKIP_HOURS if skip_hours is None else skip_hours
    if skip_hours <= 0:
        return None
    mine = [(s, f, w) for s, f, w in items if email.lower() in s.lower() or "hostinger" in f.lower()]
    sus = [(w, s) for s, f, w in mine if any(x in s.lower() for x in SUSP_WORDS) and email.lower() in s.lower()]
    if not sus:
        return None
    last_w, last_s = max(sus)
    if now - last_w > timedelta(hours=skip_hours):
        return None
    if any(w > last_w and any(x in s.lower() for x in RESTORE_WORDS) for s, f, w in mine):
        return None
    return f"Hostinger की सूचना: \"{last_s[:90]}\" ({last_w.astimezone().strftime('%d-%b %H:%M')} UTC) — {skip_hours} घंटे या 'restored' मेल तक भेजना रोका"


def suspension(acc):
    """acc के Inbox में हाल की suspended सूचना। मिले तो वाक्य, नहीं तो None (IMAP विफल हो तो भी None)।"""
    if not config.SUSPEND_CHECK or config.SUSPEND_SKIP_HOURS <= 0:
        return None
    try:
        imap = imaplib.IMAP4_SSL(config.IMAP_HOST, config.IMAP_PORT)
        try:
            imap.login(acc.email, acc.password)
            imap.select("INBOX", readonly=True)
            since = (datetime.now(timezone.utc) - timedelta(hours=config.SUSPEND_SKIP_HOURS + 24)).strftime("%d-%b-%Y")
            items = []
            for word in ("suspended", "restored", "reactivated"):
                typ, data = imap.search(None, "SINCE", since, "SUBJECT", word)
                for num in (data[0].split() if typ == "OK" and data and data[0] else [])[-20:]:
                    h = _hdr(imap, num)
                    if h:
                        items.append(h)
            return suspension_from_headers(items, acc.email)
        finally:
            try:
                imap.logout()
            except Exception:
                pass
    except Exception:
        return None
