"""Hostinger Email Automation — एंट्री पॉइंट।
उपयोग: python main.py --mode draft|send --slot 09:00 [--journal PCR] [--dry-run]
"""
import argparse
import os

import config


def parse():
    p = argparse.ArgumentParser()
    p.add_argument("--mode", choices=["draft", "send"], default=config.MODE)
    p.add_argument("--slot", choices=config.SLOTS)
    p.add_argument("--journal", choices=config.JOURNALS)
    p.add_argument("--dry-run", action="store_true")
    return p.parse_args()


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
                        except Exception as e:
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
            import time
            time.sleep(config.DELAY_ACCOUNT_SWITCH)
    report.emit()


if __name__ == "__main__":
    main()
