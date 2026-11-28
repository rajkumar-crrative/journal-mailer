"""Hostinger Email Automation — एंट्री पॉइंट।
उपयोग:
  python main.py --verify                       # सिर्फ़ Email_Check भरो
  python main.py --test-check                   # Test_Check टैब वाले टेस्ट ईमेल (8 अकाउंट)
  python main.py --mode draft|send --slot 09:00 [--journal PCR] [--dry-run]
"""
import argparse
import os
import time

import config


def parse():
    p = argparse.ArgumentParser()
    p.add_argument("--mode", choices=["draft", "send"], default=config.MODE)
    p.add_argument("--slot", choices=config.SLOTS)
    p.add_argument("--journal", choices=config.JOURNALS)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--verify", action="store_true", help="सिर्फ़ Email_Check कॉलम भरो")
    p.add_argument("--test-check", action="store_true", help="Test_Check टैब वाले ईमेल भेजो")
    return p.parse_args()


# 8 अकाउंट: (जर्नल, ईमेल)। पासवर्ड GitHub Secrets से: PASS_<JOURNAL>_<नाम>
TEST_ACCOUNTS = [
    ("IJRPA", "editor@ijrpa.com"), ("IJRPA", "Publisher@ijrpa.com"), ("IJRPA", "editorial@ijrpa.com"),
    ("IJARP", "editor@ijarp.com"), ("IJARP", "admin@ijarp.com"), ("IJARP", "editorial@ijarp.com"),
    ("PCR", "editor@pcrjournal.com"), ("PCR", "editorial@pcrjournal.com"),
]


def run_verify(book) -> None:
    from core import emailcheck
    for tab, c in emailcheck.verify_all(book).items():
        print(f"[Email_Check] {tab}: {c}")


def run_test_check(book) -> None:
    """Test_Check: Test_Option != no, Status != Sent, Email_Check = Genuine वाली हर पंक्ति पर
    8 अकाउंट से मेल (हर अकाउंट अपने जर्नल का Matter_Setup matter + Safe_Subject_Bank subject)।
    हर मेल के बीच 60 सेकंड। पूरा होने पर Status=Sent और Sent_At (IST)।"""
    from core import accounts, draft_imap, emailcheck, matter, safety, send_smtp, sheets, subjects
    try:
        ws = book.worksheet(config.TAB_TEST)
    except Exception:
        print(f"'{config.TAB_TEST}' टैब नहीं मिला — टेस्ट छोड़ा।")
        return
    print("[Email_Check] Test_Check:",
          emailcheck.verify_tab(book, config.TAB_TEST, set(), pharma_check=False, email_col="To_Email"))
    month = config.month_label()

    todo = []
    for r in sheets.records(book, config.TAB_TEST):
        to = str(r.get("To_Email", "")).strip()
        if not to or str(r.get("Test_Option", "")).strip().lower() == "no":
            continue
        if str(r.get("Status", "")).strip().lower() == "sent":
            continue
        if str(r.get(config.COL_EMAIL_CHECK, "")).strip().lower() != "genuine":
            print(f"पंक्ति {r['_row']}: {to} Genuine नहीं — छोड़ा")
            continue
        todo.append((r["_row"], to))
    print(f"Test_Check: {len(todo)} ईमेल ID पर भेजना है।")

    html_of, skip = {}, {}
    for j in config.JOURNALS:
        try:
            html, _ = matter.load(book, j, month)
            if (bad := safety.matter_problems(html, j)):
                raise RuntimeError(f"matter अस्वीकृत: {bad}")
            html_of[j] = html
        except Exception as e:
            skip[j] = str(e)
            print(f"{j}: {e} — इस जर्नल के ईमेल छोड़े जाएँगे")

    first = True
    for rownum, to in todo:
        ok = 0
        for journal, email in TEST_ACCOUNTS:
            if journal in skip:
                continue
            if not first:
                time.sleep(config.TEST_GAP)
            first = False
            try:
                subject = subjects.next_subject(book, journal, month)
                acc = accounts.Account(journal, email, config.account_password(journal, email))
                with send_smtp.Sender(acc) as s:
                    msg = s.send_one(to, subject, html_of[journal])
                saved = draft_imap.save_to_sent(acc, msg)
                ok += 1
                print(f"  OK   {journal} | {email} → {to} | Sent-कॉपी: {'हाँ' if saved else 'नहीं'}")
            except Exception as e:
                print(f"  FAIL {journal} | {email} → {to}: {e}")
        status = "Sent" if ok == len(TEST_ACCOUNTS) else "Partial"
        stamp = config.now_ist()
        ws.batch_update([{"range": f"D{rownum}:E{rownum}", "values": [[status, stamp]]}])
        print(f"पंक्ति {rownum} ({to}): {ok}/{len(TEST_ACCOUNTS)} सफल → {status} @ {stamp} IST")


def run_journal(book, journal, mode, slot, month, report, used, deadline,
                sheets, accounts, matter, subjects, safety, draft_imap, send_smtp) -> int:
    plan = sheets.slot_plan(book, slot)
    n_drafts = plan["drafts"][journal]
    pend = sheets.pending_emails(book, journal, n_drafts * config.EMAILS_PER_DRAFT, used)
    groups = safety.chunk(pend)           # सख़्ती से 50-50 (अधूरा समूह छोड़ा जाता है)
    if len(pend) % config.EMAILS_PER_DRAFT and not config.ALLOW_PARTIAL_DRAFT:
        report.notes.append(f"{journal}: {len(pend) % config.EMAILS_PER_DRAFT} ईमेल अधूरे समूह में — Pending रखे")
    if not groups:
        report.notes.append(f"{journal}: पूरे 50 Genuine Pending ईमेल नहीं मिले")
        return 0

    html, _ = matter.load(book, journal, month)
    if (bad := safety.matter_problems(html, journal)):
        raise RuntimeError(f"matter अस्वीकृत: {bad}")
    accs = accounts.load(book, journal)
    rot = accounts.rotator(accs, config.SLOTS.index(slot) * n_drafts)
    hhmm = slot.replace(":", "")
    done_count = 0

    for n, grp in enumerate(groups, start=1):
        if time.time() > deadline:
            report.notes.append(f"{journal}: समय-सीमा पूरी, बाक़ी Pending रखे")
            break
        acc = next(rot)
        emails = [r["Email"].strip() for r in grp]
        rows = [r["_row"] for r in grp]
        batch = f"BATCH_{journal}_{hhmm}_{n:02d}"
        if not safety.within_daily_cap(acc.sent, len(emails)):
            report.fail(journal, len(emails), f"{acc.email} सीमा पूरी")
            continue
        subject = subjects.next_subject(book, journal, month)
        try:
            if mode == "draft":
                draft_imap.create_draft(acc, emails, subject, html)
                sheets.update_status(book, journal, rows, config.ST_DRAFT, batch, config.now_ist())
                report.ok(journal, len(emails), draft=True)
                print(f"  DRAFT {batch} | {acc.email} | {len(emails)} BCC | {subject}")
            else:
                done, failed = [], []
                with send_smtp.Sender(acc) as s:
                    for r in grp:
                        if time.time() > deadline:
                            break
                        try:
                            s.send_one(r["Email"].strip(), subject, html)
                            done.append(r["_row"])
                        except Exception as e:
                            failed.append(r["_row"])
                            report.notes.append(f"{r['Email']}: {e}")
                        safety.pause("send")
                sheets.update_status(book, journal, done, config.ST_SENT, batch, config.now_ist())
                sheets.update_status(book, journal, failed, config.ST_FAILED, batch, config.now_ist())
                report.ok(journal, len(done))
                report.fail(journal, len(failed))
            acc.sent += len(emails)
            done_count += 1
        except Exception as e:
            sheets.update_status(book, journal, rows, config.ST_FAILED, batch, config.now_ist())
            report.fail(journal, len(emails), f"{batch}: {e}")
        safety.pause("draft" if mode == "draft" else "send")   # हर ड्राफ़्ट/मेल के बीच 60 सेकंड
    return done_count


def main():
    a = parse()
    if a.dry_run:
        os.environ["DRY_RUN"] = "1"
        config.DRY_RUN = True
    from core import accounts, draft_imap, matter, report as rep, safety, send_smtp, sheets, subjects

    book = sheets.open_book()
    if a.verify:
        run_verify(book)
        return
    if a.test_check:
        run_test_check(book)
        return

    slot = a.slot or config.current_slot()
    month = config.month_label()
    report = rep.Report(a.mode, slot, month)
    plan = sheets.slot_plan(book, slot)
    if not plan["active"]:
        print(f"स्लॉट {slot} Time_Slots_Schedule में Active नहीं — कुछ नहीं किया।")
        return
    used: set = set()
    deadline = time.time() + config.MAX_RUN_MINUTES * 60
    for j in ([a.journal] if a.journal else config.JOURNALS):
        try:
            did = run_journal(book, j, a.mode, slot, month, report, used, deadline,
                              sheets, accounts, matter, subjects, safety, draft_imap, send_smtp)
            if did and not config.DRY_RUN:
                time.sleep(config.DELAY_ACCOUNT_SWITCH)
        except Exception as e:
            report.fail(j, 0, str(e))
    report.emit()


if __name__ == "__main__":
    main()
