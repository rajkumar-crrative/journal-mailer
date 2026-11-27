"""Hostinger Email Automation — एंट्री पॉइंट।
उपयोग: python main.py --mode draft|send --slot 09:00 [--journal PCR] [--dry-run]
"""
import argparse
import os
import time
from datetime import datetime

import config

# ---- टेस्ट फ़ीचर: Test_Check टैब ----
TAB_TEST = "Test_Check"
TEST_GAP = int(os.getenv("TEST_GAP_SECONDS", 60))
TEST_ACCOUNTS = [  # (journal, ईमेल) — पासवर्ड PASS_<JOURNAL>_<नाम> secret से
    ("IJRPA", "editor@ijrpa.com"),
    ("IJRPA", "Publisher@ijrpa.com"),
    ("IJRPA", "editorial@ijrpa.com"),
    ("IJARP", "editor@ijarp.com"),
    ("IJARP", "admin@ijarp.com"),
    ("IJARP", "editorial@ijarp.com"),
    ("PCR", "editor@pcrjournal.com"),
    ("PCR", "editorial@pcrjournal.com"),
]


def parse():
    p = argparse.ArgumentParser()
    p.add_argument("--mode", choices=["draft", "send"], default=config.MODE)
    p.add_argument("--slot", choices=config.SLOTS)
    p.add_argument("--journal", choices=config.JOURNALS)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--test-check", action="store_true", help="सिर्फ़ Test_Check टैब वाले ईमेल भेजो")
    return p.parse_args()


def run_test_check(book) -> None:
    """Test_Check: To_Email की हर पंक्ति (Test_Option = check या खाली; 'no' और Status=Sent छोड़कर)
    पर 8 अकाउंट से, हर अकाउंट अपने जर्नल का matter+subject भेजता है; ईमेलों के बीच 60 सेकंड।"""
    from core import accounts, draft_imap, matter, safety, send_smtp, subjects
    try:
        ws = book.worksheet(TAB_TEST)
    except Exception:
        print(f"'{TAB_TEST}' टैब नहीं मिला — टेस्ट छोड़ा।")
        return
    month = config.month_label()
    rows = ws.get_all_records(default_blank="")
    todo = []
    for i, r in enumerate(rows, start=2):
        to = str(r.get("To_Email", "")).strip()
        opt = str(r.get("Test_Option", "")).strip().lower()
        if not to or opt == "no" or str(r.get("Status", "")).strip().lower() == "sent":
            continue
        if "@" not in to:
            print(f"पंक्ति {i}: अमान्य ईमेल '{to}' — छोड़ा")
            continue
        todo.append((i, to))
    print(f"Test_Check: {len(todo)} ईमेल ID पर भेजना है।")

    # हर जर्नल का matter एक बार लोड + जाँच
    html_of, bad_of = {}, {}
    for j in config.JOURNALS:
        try:
            html, _ = matter.load(book, j, month)
            if (bad := safety.matter_problems(html, j)):
                raise RuntimeError(f"matter अस्वीकृत: {bad}")
            html_of[j] = html
        except Exception as e:
            bad_of[j] = str(e)
            print(f"{j}: {e} — इस जर्नल के ईमेल छोड़े जाएँगे")

    first = True
    for rownum, to in todo:
        ok = 0
        for journal, email in TEST_ACCOUNTS:
            if journal in bad_of:
                continue
            if not first:
                time.sleep(TEST_GAP)
            first = False
            try:
                subject = subjects.next_subject(book, journal, month)
                acc = accounts.Account(journal, email, config.account_password(journal, email))
                with send_smtp.Sender(acc) as s:
                    msg = s.send_one(to, subject, html_of[journal])
                saved = draft_imap.save_to_sent(acc, msg)
                ok += 1
                print(f"  OK  {journal} | {email} → {to} | Sent-कॉपी: {'हाँ' if saved else 'नहीं'}")
            except Exception as e:
                print(f"  FAIL {journal} | {email} → {to}: {e}")
        status = "Sent" if ok == len(TEST_ACCOUNTS) else "Partial"
        stamp = datetime.now(config.TZ).strftime("%Y-%m-%d %H:%M:%S")
        ws.batch_update([{"range": f"D{rownum}:E{rownum}", "values": [[status, stamp]]}])
        print(f"पंक्ति {rownum} ({to}): {ok}/{len(TEST_ACCOUNTS)} सफल → {status} @ {stamp} IST")


def run_journal(book, journal, mode, slot, month, report, sheets, accounts, matter,
                subjects, safety, draft_imap, send_smtp):
    limit = config.DRAFTS_PER_SLOT * config.EMAILS_PER_DRAFT
    pend = sheets.pending_emails(book, journal, limit)
    if not pend:
        report.notes.append(f"{journal}: कोई Pending नहीं")
        return
    html, _ = matter.load(book, journal, month)
    if (bad := safety.matter_problems(html, journal)):
        raise RuntimeError(f"matter अस्वीकृत: {bad}")
    accs = accounts.load(book, journal)
    rot = accounts.rotator(accs)
    hhmm = slot.replace(":", "")
    stamp = f"{slot}:00"

    for n, grp in enumerate(safety.chunk(pend), start=1):
        acc = next(rot)
        emails = [r["Email"] for r in grp]
        rows = [r["_row"] for r in grp]
        batch = f"BATCH_{journal}_{hhmm}_{n:02d}"
        if not safety.within_daily_cap(acc.sent, len(emails)):
            report.fail(journal, len(emails), f"{acc.email} सीमा पूरी")
            continue
        subject = subjects.next_subject(book, journal, month)
        try:
            if mode == "draft":
                draft_imap.create_draft(acc, emails, subject, html)
                sheets.update_status(book, journal, rows, config.ST_DRAFT, batch, stamp)
                report.ok(journal, len(emails), draft=True)
                safety.pause("draft")
            else:
                done, failed = [], []
                with send_smtp.Sender(acc) as s:
                    for r in grp:
                        try:
                            s.send_one(r["Email"], subject, html)
                            done.append(r["_row"])
                        except Exception as e:  # एक विफल, बाकी जारी
                            failed.append(r["_row"])
                            report.notes.append(f"{r['Email']}: {e}")
                        safety.pause("send")
                sheets.update_status(book, journal, done, config.ST_SENT, batch, stamp)
                sheets.update_status(book, journal, failed, config.ST_FAILED, batch, stamp)
                report.ok(journal, len(done))
                report.fail(journal, len(failed))
            acc.sent += len(emails)
        except Exception as e:
            sheets.update_status(book, journal, rows, config.ST_FAILED, batch, stamp)
            report.fail(journal, len(emails), f"{batch}: {e}")


def main():
    a = parse()
    if a.dry_run:
        os.environ["DRY_RUN"] = "1"
        config.DRY_RUN = True
    from core import accounts, draft_imap, matter, report as rep, safety, send_smtp, sheets, subjects

    if a.test_check:
        run_test_check(sheets.open_book())
        return
    slot = a.slot or config.current_slot()
    month = config.month_label()
    report = rep.Report(a.mode, slot, month)
    book = sheets.open_book()
    for j in ([a.journal] if a.journal else config.JOURNALS):
        try:
            run_journal(book, j, a.mode, slot, month, report, sheets, accounts, matter,
                        subjects, safety, draft_imap, send_smtp)
        except Exception as e:
            report.fail(j, 0, str(e))
        if not config.DRY_RUN:
            time.sleep(config.DELAY_ACCOUNT_SWITCH)
    report.emit()


if __name__ == "__main__":
    main()
