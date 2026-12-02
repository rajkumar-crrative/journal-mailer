"""बाउंस-सफ़ाई: Inbox में आए 'Delivery failed' मेल पढ़कर खराब/बंद ईमेल शीट में Status=Bounced कर दो।
Bounced ईमेल आगे कभी नहीं उठतीं। सिर्फ़ स्थायी (permanent) विफलता गिनी जाती है; अस्थायी (mailbox full आदि) नहीं।"""
import email
import imaplib
import re
import socket
from datetime import datetime, timedelta
from email import policy

import config

ST_BOUNCED = "Bounced"
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
STRUCT = [
    re.compile(r"Final-Recipient:\s*rfc822;\s*<?([^\s>;]+)", re.I),
    re.compile(r"Original-Recipient:\s*rfc822;\s*<?([^\s>;]+)", re.I),
    re.compile(r"wasn'?t delivered to\s+<?([^\s>]+@[^\s>]+)", re.I),
    re.compile(r"delivery to the following recipient[s]? failed[^\n]*\n+\s*<?([^\s>]+@[^\s>]+)", re.I),
    re.compile(r"<([^<>\s]+@[^<>\s]+)>:\s*(?:host|Recipient|550|553|554|user|mailbox)", re.I),
]
PERMANENT = re.compile(
    r"(\b5\.\d{1,3}\.\d{1,3}\b|\b55[0-4]\b|wasn'?t delivered|does not exist|user unknown|no such user|"
    r"invalid recipient|address not found|couldn'?t be found|unable to receive|mailbox unavailable|"
    r"account (?:has been )?disabled|recipient address rejected)", re.I)
TRANSIENT = re.compile(r"(\b4\.\d{1,3}\.\d{1,3}\b|mailbox full|over quota|temporar|try again later|deferred)", re.I)
SENDER_RE = re.compile(r"(mailer-daemon|postmaster|mail delivery|delivery status)", re.I)


def _body_text(msg) -> str:
    parts = []
    for p in msg.walk():
        try:
            if p.get_content_type() == "message/delivery-status":
                for sub in p.get_payload():
                    parts.append(sub.as_string())
            elif p.get_content_type().startswith("text/"):
                parts.append(p.get_content())
            elif p.get_content_type() == "message/rfc822":
                continue
        except Exception:
            continue
    return "\n".join(parts)


def failed_addresses(raw: bytes, own_emails: set[str], sheet_emails: set[str] | None = None) -> set[str]:
    """एक बाउंस मेल से स्थायी रूप से विफल ईमेल। बाउंस न हो / अस्थायी हो तो खाली सेट।"""
    msg = email.message_from_bytes(raw, policy=policy.default)
    if not SENDER_RE.search(str(msg.get("From", "")) + " " + str(msg.get("Subject", ""))):
        return set()
    text = _body_text(msg)
    if not PERMANENT.search(text):
        return set()
    if TRANSIENT.search(text) and not re.search(r"\b5\.\d{1,3}\.\d{1,3}\b|wasn'?t delivered|does not exist|user unknown", text, re.I):
        return set()
    found = set()
    for rx in STRUCT:
        for m in rx.findall(text):
            found.add(m.strip().strip("<>").lower())
    if not found and sheet_emails:                       # ढाँचा न मिले तो शीट की ईमेल से मिलान
        found = {e.lower() for e in EMAIL_RE.findall(text)} & sheet_emails
    domains = {e.split("@")[-1] for e in own_emails}
    return {e for e in found if e not in own_emails and e.split("@")[-1] not in domains
            and not SENDER_RE.search(e) and "@" in e}


def collect(accounts_list, sheet_emails: set[str], days: int | None = None, log=print) -> set[str]:
    """सारे अकाउंट के Inbox से बाउंस हुई ईमेल।"""
    days = days or config.BOUNCE_DAYS
    since = (datetime.now() - timedelta(days=days)).strftime("%d-%b-%Y")
    own = {a.email.lower() for a in accounts_list}
    out: set[str] = set()
    for acc in accounts_list:
        try:
            socket.setdefaulttimeout(40)
            imap = imaplib.IMAP4_SSL(config.IMAP_HOST, config.IMAP_PORT)
            imap.login(acc.email, acc.password)
            imap.select("INBOX", readonly=True)
            ids = set()
            for who in ("mailer-daemon", "postmaster"):
                _, d = imap.search(None, "SINCE", since, "FROM", who)
                ids.update((d[0] or b"").split())
            n = 0
            for i in sorted(ids)[-300:]:
                _, data = imap.fetch(i, "(BODY.PEEK[])")
                if data and data[0] and isinstance(data[0], tuple):
                    out |= failed_addresses(data[0][1], own, sheet_emails)
                    n += 1
            imap.logout()
            log(f"  बाउंस जाँच {acc.email}: {n} मेल पढ़े")
        except Exception as e:
            log(f"  बाउंस जाँच {acc.email} छोड़ी: {str(e)[:80]}")
    return out


def mark(book, bad: set[str], log=print) -> int:
    """शीट के दोनों ईमेल-टैब में इन ईमेल का Status=Bounced (पहले से Bounced हो तो छोड़ो)।"""
    from core import sheets
    total = 0
    for tab in (config.TAB_ARP_RPA, config.TAB_PCR):
        ws = book.worksheet(tab)
        vals = ws.get_all_values()
        if not vals:
            continue
        head = [h.strip() for h in vals[0]]
        ei, si = head.index("Email"), head.index("Status")
        L = sheets.col_letter(si + 1)
        upd = []
        for r, row in enumerate(vals[1:], start=2):
            e = (row[ei] if ei < len(row) else "").strip().lower()
            st = (row[si] if si < len(row) else "").strip()
            if e in bad and st != ST_BOUNCED:
                upd.append({"range": f"{L}{r}", "values": [[ST_BOUNCED]]})
        if upd and not config.DRY_RUN:
            ws.batch_update(upd)
        log(f"  {tab}: {len(upd)} ईमेल Bounced{' (dry-run: लिखा नहीं)' if config.DRY_RUN else ''}")
        total += len(upd)
    return total


def run(book, log=print) -> int:
    """बाउंस पढ़ो और शीट साफ़ करो। कोई भी गड़बड़ हो तो मुख्य काम नहीं रुकता (अपवाद निगल लेता है)।"""
    from core import accounts, sheets
    try:
        sheet_emails = set()
        for tab in (config.TAB_ARP_RPA, config.TAB_PCR):
            sheet_emails |= {str(r.get("Email", "")).strip().lower() for r in sheets.records(book, tab)}
        accs = accounts.load_all(book)
        bad = collect(accs, sheet_emails, log=log)
        log(f"बाउंस: कुल {len(bad)} खराब ईमेल मिलीं")
        return mark(book, bad, log) if bad else 0
    except Exception as e:
        log(f"बाउंस-सफ़ाई छोड़ी (काम जारी): {str(e)[:100]}")
        return 0
