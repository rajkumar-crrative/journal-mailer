"""Hostinger Email Automation — एंट्री पॉइंट।
उपयोग:
  python main.py --verify                          # Email_Check (Genuine/Invalid) भरो
  python main.py --test-check                      # Test_Check: 8 अकाउंट से 8 मेल, 1 मिनट के अंतर पर
  python main.py --mode send --slot 06:00          # स्लॉट रन: 3 जर्नल एक साथ, ड्राफ़्ट बनाओ + भेजो
  python main.py --mode draft --slot 06:00         # सिर्फ़ ड्राफ़्ट बनाओ (भेजो नहीं)
  (किसी में भी --dry-run: कुछ नहीं बनता/भेजा जाता, शीट में कुछ नहीं लिखा जाता)
"""
import argparse
import itertools
from datetime import timedelta
import os
import time
from concurrent.futures import ThreadPoolExecutor

import config


def log(msg: str) -> None:
    print(f"[{config.now_ist()[11:]}] {msg}", flush=True)


def parse():
    p = argparse.ArgumentParser()
    p.add_argument("--mode", choices=["send", "draft"], default=config.MODE)
    p.add_argument("--slot")
    p.add_argument("--journal", choices=config.JOURNALS)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--verify", action="store_true")
    p.add_argument("--test-check", action="store_true")
    p.add_argument("--bounce", action="store_true", help="सिर्फ़ बाउंस-सफ़ाई")
    return p.parse_args()


def body_peek(html: str) -> str:
    """लॉग के लिए बॉडी की झलक: कुल अक्षर + शुरुआत (ताकि दिखे कि matter गया, subject नहीं)।"""
    import re
    t = " ".join(re.sub(r"<[^>]+>", " ", html or "").split())
    return f"{len(t)} अक्षर | {t[:70]}…"


# --------------------------------------------------------------------------- verify
def run_verify(book) -> None:
    from core import emailcheck
    for tab, c in emailcheck.verify_all(book).items():
        log(f"[Email_Check] {tab}: {c}")


# --------------------------------------------------------------------------- test
def run_test_check(book) -> None:
    """Test_Check की सभी eligible ईमेल (Test_Option != no, Status != Sent, Genuine) एक साथ BCC में।
    8 अकाउंट में से हर एक एक मेल भेजता है (अपने जर्नल का matter + subject), हर मेल के बीच 1 मिनट।
    पूरा होने पर सभी पंक्तियों में Status=Sent और Sent_At (IST)।"""
    from core import accounts, delivery, emailcheck, matter, safety, sheets, subjects
    try:
        ws = book.worksheet(config.TAB_TEST)
    except Exception:
        log(f"'{config.TAB_TEST}' टैब नहीं मिला — टेस्ट छोड़ा।")
        return
    log(f"[Email_Check] Test_Check: " + str(emailcheck.verify_tab(
        book, config.TAB_TEST, set(), pharma_check=False, email_col="To_Email")))
    month = config.month_label()

    import re as _re
    rows, recipients, seen = [], [], set()
    allrows = sheets.records(book, config.TAB_TEST)
    log(f"Test_Check: शीट में {len(allrows)} पंक्तियाँ पढ़ीं")
    for r in allrows:
        cell = str(r.get("To_Email", "")).strip()
        opt = str(r.get("Test_Option", "")).strip().lower()
        st = str(r.get("Status", "")).strip().lower()
        chk = str(r.get(config.COL_EMAIL_CHECK, "")).strip().lower()
        if not cell:
            continue
        if st == "sent" and config.TEST_IGNORE_SENT:
            log(f"  पंक्ति {r['_row']}: पहले Sent था, पर हाथ का टेस्ट है — फिर भेजेंगे")
        if opt == "no":
            log(f"  पंक्ति {r['_row']}: Test_Option=no — छोड़ा"); continue
        if st == "sent" and not config.TEST_IGNORE_SENT:
            log(f"  पंक्ति {r['_row']}: पहले से Sent — छोड़ा"); continue
        if chk != "genuine":
            log(f"  पंक्ति {r['_row']}: {cell} Email_Check={chk or 'खाली'} — छोड़ा"); continue
        rows.append(r["_row"])
        for to in _re.split(r"[,;\s]+", cell):           # एक सेल में कई ईमेल हों तो भी
            if to and to.lower() not in seen:
                seen.add(to.lower())
                recipients.append(to)
                log(f"  पंक्ति {r['_row']}: {to} ✓ To में जुड़ी")
    recipients = recipients[: config.EMAILS_PER_DRAFT]
    if not recipients:
        log("Test_Check: भेजने के लिए कोई ईमेल नहीं।")
        return
    log(f"Test_Check: {len(recipients)} ईमेल एक ही मेल के To में, हर अकाउंट से 1 मेल।")

    accs = accounts.load_all(book)
    html_of, skip = {}, {}
    for j in config.JOURNALS:
        try:
            html = matter.load(book, j, month)[0]
            if (bad := safety.matter_problems(html, j, month)):
                raise RuntimeError(f"matter अस्वीकृत: {bad}")
            html_of[j] = html
        except Exception as e:
            skip[j] = str(e)
            log(f"{j}: {e} — इस जर्नल के अकाउंट से मेल छोड़े जाएँगे")

    ok, tried = 0, 0
    for acc in accs:
        if acc.journal in skip:
            continue
        if tried:
            time.sleep(config.TEST_GAP)                      # हर मेल के बीच 1 मिनट
        tried += 1
        subject = subjects.next_subject(book, acc.journal, month)
        res = delivery.deliver(acc, recipients, subject, html_of[acc.journal], "send", recipients_in_to=True)   # टेस्ट: आपकी ईमेल To में
        flag = "OK  " if res.outcome == "done" else "FAIL"
        log(f"  {flag} {acc.journal} | {acc.email} | {len(recipients)} ईमेल To में | {subject} | {res.outcome} {res.note}\n      बॉडी: {body_peek(html_of[acc.journal])}")
        ok += res.outcome == "done"
    status = "Sent" if ok == len(accs) else "Partial"
    stamp = config.now_ist()
    ci, si = sheets.header_index(book, config.TAB_TEST, "Status"), sheets.header_index(book, config.TAB_TEST, "Sent_At")
    if not config.DRY_RUN:
        for col, val in ((ci, status), (si, stamp)):
            L = sheets.col_letter(col + 1)
            ws.batch_update([{"range": f"{L}{r}", "values": [[val]]} for r in rows])
    log(f"Test_Check: {ok}/{len(accs)} मेल गए → {len(rows)} पंक्तियों में Status={status} @ {stamp} IST")


# --------------------------------------------------------------------------- slot run
def _apply(book, sheets, journal, rows, emails, res, mode, batch):
    """डिलीवरी के नतीजे के हिसाब से शीट का Status लिखो। लौटाता है (गए, विफल) की गिनती।"""
    good = config.ST_SENT if mode == "send" else config.ST_DRAFT
    now = config.now_ist()
    if res.outcome == "done":
        refused = {e.lower() for e in res.refused}
        bad_rows = [r for r, e in zip(rows, emails) if e.lower() in refused]
        ok_rows = [r for r in rows if r not in bad_rows]
        sheets.update_status(book, journal, ok_rows, good, batch, now)
        sheets.update_status(book, journal, bad_rows, config.ST_FAILED, batch, now)
        return len(ok_rows), len(bad_rows)
    if res.outcome == "revert":
        sheets.update_status(book, journal, rows, config.ST_PENDING, "", "")
        return 0, 0
    if res.outcome == "failed":
        sheets.update_status(book, journal, rows, config.ST_FAILED, batch, now)
        return 0, len(rows)
    sheets.update_status(book, journal, rows, config.ST_CHECK, batch, now)   # unknown
    return 0, len(rows)


def journal_worker(journal, groups, mode, slot, month, report, deadline, html, subj_list, accs,
                   book_factory, sheets, safety, delivery, accounts, slot_idx=None, reserve=None, first_no=1) -> None:
    """एक जर्नल के सारे ड्राफ़्ट एक-एक करके, 2-4 मिनट के अंतर पर। बाक़ी जर्नल साथ-साथ अपने थ्रेड में।"""
    try:
        book = book_factory()
        if slot_idx is None:
            slot_idx = config.SLOTS.index(slot) if slot in config.SLOTS else 0
        want = config.slot_account(slot_idx, journal)        # इस स्लॉट + जर्नल की तय ID (config.SLOT_ACCOUNTS)
        strict = bool(want) and config.STRICT_SLOT_ACCOUNT
        primary = next((i for i, x in enumerate(accs) if want and x.email.lower() == want.lower()), None)
        if primary is None:
            if strict and not config.SUSPEND_FALLBACK:
                msg = f"तय ID {want} Hostinger_Accounts में Active नहीं मिली — दूसरी ID से नहीं भेजा, जर्नल रोका"
                log(f"  [रुका] {journal}: स्लॉट {slot}: {msg}")
                report.fail(journal, 0, msg)
                return
            primary = slot_idx % len(accs)
        rot = accounts.Rotator(accs, primary)
        report.planned[journal] = accs[primary].email
        log(f"  {journal}: स्लॉट {slot} (क्रम {slot_idx + 1}) की तय ID = {accs[primary].email}"
            f"{' — सिर्फ़ यही, दूसरी ID कभी नहीं' if strict else ' (सारे ड्राफ़्ट इसी से)'}")
        if mode == "send":                                   # Hostinger की "suspended" सूचना हो तो उस ID से कोशिश ही नहीं (हालत बिगड़ती है)
            from core import guard
            susp = guard.suspension(accs[primary])
            if susp:
                msg = f"{accs[primary].email}: {susp}"
                log(f"  [रुका] {journal}: {msg}")
                report.fail(journal, 0, msg)
                report.alert(f"{journal}: {accs[primary].email} Hostinger ने सस्पेंड किया — भेजना रोका। Hostinger में चालू करवाएँ।")
                if strict and not config.SUSPEND_FALLBACK:
                    return
                accs[primary].disabled, accs[primary].note = True, susp
                log(f"  ↪ {journal}: SUSPEND_FALLBACK=1 — इसी जर्नल की अगली Active ID से भेजेंगे")
        subj = itertools.cycle(subj_list)
        # रोज़ नया subject: दिन के हिसाब से शुरुआत (दिन×20 + स्लॉट×5), इसलिए आज के 20 subject कल दोहराते नहीं
        offset = (config.now_ist_dt().toordinal() * 20 + slot_idx * len(groups)) % len(subj_list)
        for _ in range(offset):
            next(subj)
        hhmm = slot.replace(":", "")
        sent_set, bstate = set(), {"bounced": 0}
        for pos, grp in enumerate(groups):
            n = first_no + pos                               # आज इसी स्लॉट के पहले ड्राफ़्ट हो चुके हों तो नंबर आगे से (Batch_ID/From रोटेशन जारी)
            if time.time() > deadline:
                report.note(f"{journal}: समय-सीमा पूरी — बाक़ी ड्राफ़्ट Pending रखे")
                return
            if mode == "send" and config.LIVE_CHECK:         # ड्राफ़्ट बनाने/भेजने से ठीक पहले आख़िरी जाँच: गलत/bounce वाली ईमेल हटाओ, सुरक्षित सूची से बदलो
                grp = _live_filter(book, sheets, journal, accs[primary], grp, reserve if reserve is not None else [], report, sent_set, bstate)
                if config.BOUNCE_STOP_RATE > 0 and len(sent_set) + bstate["bounced"] >= 50 and \
                        bstate["bounced"] / (len(sent_set) + bstate["bounced"]) > config.BOUNCE_STOP_RATE:
                    report.note(f"🛑 {journal}: भेजी {len(sent_set) + bstate['bounced']} में से {bstate['bounced']} bounce — ID बचाने के लिए जर्नल रोका")
                    report.alert(f"{journal}: bounce दर ज़्यादा — स्लॉट रोका, सूची की ईमेल जाँचें")
                    return
                if not grp:
                    report.note(f"{journal}: ड्राफ़्ट {n} की सारी ईमेल जाँच में गलत निकलीं — छोड़ा")
                    continue
            emails = [r["Email"].strip() for r in grp]
            rows = [r["_row"] for r in grp]
            batch = f"BATCH_{journal}_{hhmm}_{n:02d}"
            subject = next(subj)
            placed = False
            rot.i = primary                                  # हर ड्राफ़्ट उसी अकाउंट से; बंद हो तभी अगला
            for _ in range(1 if (strict and not config.SUSPEND_FALLBACK) else len(accs)):   # सख़्त: सिर्फ़ तय ID; वरना बंद होने पर इसी जर्नल की अगली ID
                acc = rot.next()
                if acc is None:
                    break
                if not safety.within_daily_cap(acc.sent, len(emails)):
                    acc.disabled, acc.note = True, "दैनिक सीमा"
                    continue
                frm = config.from_for_draft(journal, acc.email, n - 1)        # 5-ID रोटेशन: ड्राफ़्ट n → ग्रुप की n-वीं From ID
                report.group(journal, slot, acc.email, config.from_ids(journal, acc.email))
                sheets.update_status(book, journal, rows, config.ST_SENDING, batch, config.now_ist())  # दावा
                try:
                    res = delivery.deliver(acc, emails, subject, html, mode, from_addr=frm)
                except Exception as e:                       # अनपेक्षित गलती: पंक्तियाँ "Sending" में अटकें नहीं; Check = सुरक्षित (दोहराव नहीं)
                    res = delivery.Result("unknown", note=f"अनपेक्षित गलती: {str(e)[:120]}")
                ok_n, bad_n = _apply(book, sheets, journal, rows, emails, res, mode, batch)
                log(f"  {journal} {batch} | लॉगिन {acc.email} | From {res.from_used or frm} | {min(len(emails), config.TO_COUNT)} To + {max(len(emails) - config.TO_COUNT, 0)} Bcc | {res.outcome} "
                    f"(गए {ok_n}, विफल {bad_n}) {res.note}\n      विषय: {subject}\n      बॉडी: {body_peek(html)}")
                if res.outcome == "done":
                    acc.sent += len(emails)
                    sent_set.update(e.lower() for e in emails[:len(emails) - bad_n] if e)
                    report.ok(journal, ok_n, draft=True, acct=acc.email, frm=res.from_used or frm)
                    if "ठुकराई" in (res.note or "") and "alias" in (res.note or ""):
                        report.note(f"{journal}: {batch} — {res.note[:160]}")
                    if "Sent-कॉपी नहीं" in (res.note or ""):
                        report.nocopy[journal] += 1
                    if bad_n:
                        report.fail(journal, bad_n, f"{batch}: {bad_n} ईमेल सर्वर ने ठुकराईं")
                    if bad_n / max(len(emails), 1) > config.MAX_REFUSED_RATIO:     # सिर्फ़ चेतावनी: काम नहीं रुकता
                        report.note(f"{journal}: {batch} में {bad_n}/{len(emails)} ईमेल ठुकराईं (Failed मार्क — आगे नहीं भेजी जाएँगी)")
                    placed = True
                    if config.REFUSED_STOP > 0 and bad_n >= config.REFUSED_STOP:       # सूची गंदी: और भेजने से ID की साख गिरेगी
                        report.note(f"🛑 {journal}: {batch} में {bad_n} ईमेल ठुकराईं (सीमा {config.REFUSED_STOP}) — ID बचाने के लिए इस स्लॉट में जर्नल रोका")
                        log(f"  [रुका] {journal}: {bad_n} ठुकराई ≥ {config.REFUSED_STOP}")
                        return
                    break
                report.fail(journal, bad_n, f"{batch} [{acc.email}] {res.outcome}: {res.note}")
                if res.outcome == "revert" and res.disable_account:
                    acc.disabled, acc.note = True, res.note
                    log(f"  ⚠ {acc.email} इस रन के लिए बंद ({res.note[:80]})")
                    continue                                 # अगले अकाउंट से वही ड्राफ़्ट
                placed = True                                # अन्य नतीजे पर इस ड्राफ़्ट से आगे बढ़ो
                break
            if not placed:
                why = (f"तय ID {accs[primary].email} से नहीं जा सका ({accs[primary].note or 'विफल'}) — दूसरी ID से नहीं भेजा, जर्नल रोका"
                       if (strict and not config.SUSPEND_FALLBACK) else "सारे अकाउंट बंद — जर्नल रोका")
                log(f"  [रुका] {journal}: {why}")
                report.note(f"{journal}: {why}; ईमेल Pending हैं")
                return
            if pos < len(groups) - 1:
                safety.pause("batch")                        # अगले ड्राफ़्ट से पहले 2-4 मिनट
    except Exception as e:
        report.fail(journal, 0, f"{journal} थ्रेड एरर: {e}")


def _live_filter(book, sheets, journal, acc, grp, reserve, report, sent=None, state=None) -> list:
    """एक ड्राफ़्ट की ईमेल भेजने से ठीक पहले: (1) फिर से preflight (2) भेजने वाली ID के Inbox के ताज़ा bounce से मिलान।
    गलत वाली हटती हैं (Invalid / Bounced मार्क), उनकी जगह reserve की साफ़ ईमेल आती हैं। जाँच खुद विफल हो तो ड्राफ़्ट जैसा है वैसा।"""
    from core import bounce, guard
    emails = [r["Email"].strip() for r in grp]
    bad_inv, bad_bounce = {}, {}
    try:
        bad_inv = guard.preflight(emails)
    except Exception:
        pass
    if config.LIVE_BOUNCE_CHECK:
        try:
            watch = {e.lower() for e in emails} | set(sent or ())
            got = bounce.collect([acc], watch, days=config.LIVE_BOUNCE_DAYS, log=lambda *a, **k: None)
            mine = {x.lower() for x in emails}
            bad_bounce = {e: v for e, v in got.items() if e in mine}
            learned = {e: v for e, v in got.items() if e in (sent or ()) and e not in mine}
            if learned:                                       # इसी रन में भेजी ईमेल bounce हुईं: एक बार भी हुई तो Bounced मार्क + उसी डोमेन की आगे की ईमेल हटाओ
                if state is not None:
                    state["bounced"] = state.get("bounced", 0) + len(learned)
                    sent.difference_update(learned)
                try:
                    bounce.mark(book, learned, lambda *a, **k: None)
                except Exception:
                    pass
                bad_doms = {e.rsplit("@", 1)[-1] for e, (why, _a) in learned.items() if _domain_fail(why)}
                if state is not None and config.DOMAIN_BOUNCE_DROP > 0:       # एक ही डोमेन से बार-बार bounce = उस डोमेन की बाक़ी सूची भी गंदी
                    cnt = state.setdefault("dom_cnt", {})
                    for e in learned:
                        d = e.rsplit("@", 1)[-1]
                        cnt[d] = cnt.get(d, 0) + 1
                        from core import guard as _g
                        tot = cnt[d] + sum(1 for x in sent if x.rsplit("@", 1)[-1] == d)
                        if cnt[d] >= config.DOMAIN_BOUNCE_DROP and cnt[d] / max(tot, 1) >= 0.3 and d not in _g.BIG_FREE:
                            bad_doms.add(d)
                if state is not None:
                    state.setdefault("dom_bad", set()).update(bad_doms)
                report.note(f"🛡 {journal}: इसी रन में भेजी {len(learned)} ईमेल bounce हुईं — Bounced मार्क"
                            + (f", डोमेन {', '.join(sorted(bad_doms))} की आगे की ईमेल हटाईं" if bad_doms else ""))
        except Exception:
            pass
    if state and state.get("dom_bad"):                      # इस रन में जो डोमेन गंदे निकले, उनकी आगे की ईमेल हर ड्राफ़्ट में हटाओ
        for r in grp:
            e = r["Email"].strip().lower()
            if e.rsplit("@", 1)[-1] in state["dom_bad"] and e not in bad_bounce:
                bad_bounce[e] = ("डोमेन में बार-बार bounce", acc.email)
    if not bad_inv and not bad_bounce:
        return grp
    keep, drop_inv, drop_b, drop_dom = [], [], [], []
    for r in grp:
        e = r["Email"].strip()
        if e in bad_inv:
            drop_inv.append(r)
        elif e.lower() in bad_bounce:
            (drop_dom if str(bad_bounce[e.lower()][0]).startswith("डोमेन") else drop_b).append(r)   # डोमेन की वजह से छोड़ी ईमेल खुद bounce नहीं हुईं: सिर्फ़ इस रन में छोड़ो, शीट में Bounced मार्क नहीं
        else:
            keep.append(r)
    try:
        if drop_inv:
            sheets.mark_invalid(book, journal, [r["_row"] for r in drop_inv])
        if drop_b:
            bounce.mark(book, {r["Email"].strip().lower(): bad_bounce[r["Email"].strip().lower()] for r in drop_b}, lambda *a, **k: None)
    except Exception as e:
        report.note(f"{journal}: गलत ईमेल शीट में मार्क नहीं हो पाईं ({str(e)[:60]}) — फिर भी भेजी नहीं जाएँगी")
    need, added = len(grp) - len(keep), 0
    while need > 0 and reserve:
        r = reserve.pop(0)
        try:
            if guard.preflight([r["Email"]]):
                try:
                    sheets.mark_invalid(book, journal, [r["_row"]])
                except Exception:
                    pass
                continue
        except Exception:
            pass
        keep.append(r); need -= 1; added += 1
    eg = "; ".join([f"{r['Email']} (गलत रूप/डोमेन)" for r in drop_inv[:2]] + [f"{r['Email']} (bounce)" for r in drop_b[:2]])
    log(f"  🛡 {journal}: भेजने से ठीक पहले {len(drop_inv) + len(drop_b) + len(drop_dom)} ईमेल हटाईं ({eg}); reserve से {added} बदलीं; ड्राफ़्ट अब {len(keep)} ईमेल का")
    report.note(f"🛡 {journal}: भेजने से ठीक पहले {len(drop_inv)} गलत (Invalid) + {len(drop_b)} bounce वाली + {len(drop_dom)} गंदे डोमेन की (इस रन में छोड़ी, Pending रहेंगी) ईमेल हटाईं, reserve से {added} बदलीं — जैसे {eg}"
                + ("" if len(keep) == len(grp) else f" | ⚠ ड्राफ़्ट {len(keep)}/{len(grp)} ईमेल का रहा"))
    return keep


def _domain_fail(why) -> bool:
    w = str(why).lower()
    return any(k in w for k in ("domain", "host not found", "no mx", "unrouteable", "5.1.2", "dns", "not found"))


_RISKY: dict = {}


def _pick_verified(book, sheets, j, want, used, report) -> list:
    """नई (Pending) ईमेल उठाओ, भेजने से पहले जाँचो; गलत वाली Invalid मार्क करके उनकी जगह नई उठाओ (अधिकतम PREFLIGHT_ROUNDS बार)।"""
    if not config.PREFLIGHT:
        return sheets.pending_emails(book, j, want, used)
    from core import guard
    out, dropped = [], {}
    risky = set()
    try:
        tab = config.EMAIL_TAB_FOR[j]
        if tab not in _RISKY:
            _RISKY[tab] = guard.risky_domains(sheets.records(book, tab))
        risky = _RISKY[tab]
    except Exception:
        pass
    for _ in range(max(config.PREFLIGHT_ROUNDS, 1)):
        need = want - len(out)
        if need <= 0:
            break
        cand = sheets.pending_emails(book, j, need, used)
        if not cand:
            break
        try:
            bad = guard.preflight([r["Email"] for r in cand])
        except Exception:
            bad = {}
        for r in cand:
            d = r["Email"].strip().lower().rsplit("@", 1)[-1]
            if r["Email"] not in bad and d in risky:
                bad[r["Email"]] = f"डोमेन {d} पर पहले ज़्यादातर bounce"
        badrows = [r["_row"] for r in cand if r["Email"] in bad]
        if badrows:
            try:
                sheets.mark_invalid(book, j, badrows)
            except Exception as e:
                report.note(f"{j}: Invalid मार्क नहीं हो पाईं ({str(e)[:60]}) — फिर भी भेजी नहीं जाएँगी")
            for r in cand:
                if r["Email"] in bad:
                    dropped[r["Email"]] = bad[r["Email"]]
        out += [r for r in cand if r["Email"] not in bad]
    if dropped:
        eg = "; ".join(f"{e} ({w})" for e, w in list(dropped.items())[:3])
        log(f"  🛡 {j}: भेजने से पहले की जाँच में {len(dropped)} ईमेल गलत मिलीं → Invalid, नई उठाईं। उदाहरण: {eg}")
        report.note(f"🛡 {j}: भेजने से पहले की जाँच में {len(dropped)} ईमेल गलत मिलीं (Email_Check=Invalid), उनकी जगह नई ली गईं — जैसे {eg}")
    return out


def _progress_alert(report) -> bool:
    """स्लॉट के सारे ड्राफ़्ट पूरे न हुए हों तो साफ़ चेतावनी (और GitHub warning)। लौटाता है: कोई अधूरा है?"""
    short = [(j, b + report.stats[j]["drafts"], p) for j, (b, p) in report.progress.items() if b + report.stats[j]["drafts"] < p]
    for j, got, plan in short:
        msg = f"{j}: स्लॉट {report.slot} में {got}/{plan} ड्राफ़्ट ही हुए — बाक़ी Pending हैं; कारण ऊपर की सूचनाओं/नोट्स में। बचे हुए भेजने के लिए Actions में यही slot={report.slot} दोबारा चलाएँ (जो हो चुके वे दोहराएँगे नहीं)।"
        report.alert(msg)
        print(f"::warning title=स्लॉट अधूरा ({j})::{msg}", flush=True)
    return bool(short)


def _notify_emails(report, book, slot, events) -> bool:
    """नई ईमेल कम पड़ीं/ख़त्म हुईं तो साफ़ सूचना: रिपोर्ट के ऊपर, GitHub warning, और शीट का Email_Alert टैब।"""
    if not events:
        return False
    from core import sheets as sheets_mod
    rows = []
    for j, new_n, old_n, want, state in events:
        msg = f"{j}: नई Pending {new_n} मिलीं, चाहिए {want} — {state}" + (f" (पुरानी {old_n} उठाईं)" if old_n else "")
        report.alert(msg)
        print(f"::warning title=शीट में ईमेल कम ({j})::{msg}", flush=True)
        rows.append([config.now_ist(), slot, j, new_n, old_n, want, state])
    err = sheets_mod.log_alert(book, rows)
    if err:
        report.note(err)
    report.alert("शीट में नई ईमेल जोड़ दें — जोड़ते ही सिस्टम फिर नई ईमेल पहले उठाएगा, पुरानी छोड़ देगा।")
    return True


def run_slot(book, a) -> bool:
    from core import accounts, delivery, matter, report as rep, safety, sheets, subjects
    slot = (a.slot or "").strip()
    now_hm = config.now_ist_dt().strftime("%H:%M")
    if not slot:                                             # खाली = अभी के समय की 2-घंटे वाली विंडो का स्लॉट
        slot, why = config.slot_for_time(now_hm)
        log(f"स्लॉट खाली — अभी {now_hm}: {why}")
    else:
        slot = config.norm_slot(slot)                        # "6:00" → "06:00"
        if slot not in config.SLOTS:                         # दिया समय स्लॉट का समय नहीं → उसी समय की विंडो वाला स्लॉट
            real, why = config.slot_for_time(slot)
            log(f"दिया समय {slot} स्लॉट-समय नहीं — {why}")
            slot = real
    slot_idx = config.SLOTS.index(slot)                      # अकाउंट/सब्जेक्ट/प्लान सब इसी एक क्रम से (दूसरे स्लॉट की ID नहीं मिलेगी)
    log(f"सक्रिय स्लॉट {slot} (क्रम {slot_idx + 1}/{len(config.SLOTS)}) — अब अकाउंट इसी क्रम से")
    month = config.month_label()
    report = rep.Report(a.mode, slot, month)
    report.dry = bool(config.DRY_RUN)
    if config.DRY_RUN:
        log("⚠️ DRY-RUN चालू है — कोई मेल नहीं जाएगा, शीट में कुछ नहीं लिखा जाएगा (असली भेजने के लिए dry_run=0)")
    if config.BOUNCE_CLEAN:                                  # खराब ईमेल पहले हटाओ, फिर नई चुनो
        try:                                                 # कोई भी गड़बड़ हो (फ़ाइल न मिले तब भी) तो मुख्य काम नहीं रुकता
            from core import bounce
            bounce.run(book, log)
        except Exception as e:
            log(f"बाउंस-सफ़ाई छोड़ी (काम जारी): {str(e)[:100]}")
    used: set = set()                                        # एक ईमेल दो ड्राफ़्ट/जर्नल में नहीं
    plan = sheets.slot_plan(book, slot, slot_idx)
    if not plan["active"]:
        log(f"स्लॉट {slot} Time_Slots_Schedule में Active नहीं — मुख्य भेजना नहीं किया।")
        _manual_step(book, a, slot, slot_idx, month, used, report)
        return

    jobs = []
    events: list = []                                        # (जर्नल, नई Pending, पुरानी उठाईं, चाहिए, स्थिति)
    for j in ([a.journal] if a.journal else config.JOURNALS):
        plan_n = plan["drafts"][j]
        done_n, max_no = 0, 0
        try:
            done_n, max_no = sheets.done_drafts(book, j, slot)
        except Exception as e:
            report.note(f"{j}: आज के हो चुके ड्राफ़्ट गिन नहीं पाया ({str(e)[:60]}) — पूरे {plan_n} मान रहा हूँ")
        report.progress[j] = (done_n, plan_n)
        n = plan_n - done_n                                  # बचे हुए ड्राफ़्ट (पूरा स्लॉट हो चुका हो तो 0 — दोबारा नहीं भेजता)
        if n <= 0:
            log(f"  ✅ {j}: स्लॉट {slot} के सारे {plan_n} ड्राफ़्ट आज पहले ही हो चुके — कुछ नहीं भेजा")
            continue
        if done_n:
            log(f"  ↻ {j}: स्लॉट {slot} के {done_n}/{plan_n} ड्राफ़्ट आज हो चुके — बचे {n} अब भेज रहा हूँ (ड्राफ़्ट-नंबर {max_no + 1} से)")
        want = n * config.EMAILS_PER_DRAFT
        pend = _pick_verified(book, sheets, j, want + (config.RESERVE_N if config.LIVE_CHECK else 0), used, report)
        reserve, pend = pend[want:], pend[:want]             # आख़िरी RESERVE_N = बदलने के लिए सुरक्षित (शीट में Pending ही रहती हैं)
        new_n, old_n = len(pend), 0
        if config.RECYCLE and len(pend) < want:              # नई ईमेल कम पड़ीं → शीट की पहली पंक्ति से पुरानी (Sent) ईमेल उठाओ
            try:
                again = sheets.recycle_emails(book, j, want - len(pend), used)
            except Exception as e:
                again = []
                report.note(f"{j}: ♻ पुरानी ईमेल उठाने में गलती (काम जारी): {str(e)[:80]}")
            if again and config.PREFLIGHT:
                try:
                    from core import guard
                    bad_again = guard.preflight([r["Email"] for r in again])
                    again = [r for r in again if r["Email"] not in bad_again]
                except Exception:
                    pass
            if again:
                old_n = len(again)
                pend = pend + again
                log(f"  ♻ {j}: नई Pending {len(pend) - len(again)} ही थीं — शीट के ऊपर से {len(again)} पुरानी ईमेल दोबारा उठाईं")
                report.note(f"♻ {j}: नई Pending सिर्फ़ {len(pend) - len(again)} थीं (चाहिए {want}) — शीट की पहली पंक्ति से {len(again)} पुरानी (पहले भेजी) ईमेल दोबारा भेजी जा रही हैं। शीट में नई ईमेल जोड़ते रहें।")
        groups = safety.chunk(pend)                          # सख़्ती से 50-50
        if len(pend) < want:
            events.append((j, new_n, old_n, want, ("पुरानी ईमेल भी कम पड़ीं — भेजने लायक ईमेल ख़त्म" if config.RECYCLE else "ईमेल ख़त्म (RECYCLE बंद)")))
        elif old_n:
            events.append((j, new_n, old_n, want, "नई कम पड़ीं — पुरानी ईमेल दोबारा उठाईं"))
        extra = len(pend) % config.EMAILS_PER_DRAFT
        if extra and not config.ALLOW_PARTIAL_DRAFT:
            report.note(f"{j}: {extra} ईमेल अधूरे समूह में — Pending रखे")
        if not groups:
            report.note(f"{j}: पूरे 50 Genuine Pending ईमेल नहीं मिले")
            continue
        try:
            html = matter.load(book, j, month)[0]
            if (bad := safety.matter_problems(html, j)):
                raise RuntimeError(f"matter अस्वीकृत: {bad}")
            if (bp := delivery.body_problem("", html)):
                raise RuntimeError(f"{j} matter खराब: {bp} (Matter_Setup जाँचो)")
            for w in safety.matter_warnings(html):
                report.note(f"{j} matter चेतावनी: {w}")
            jobs.append((j, groups, html, subjects.load(book, j, month), accounts.load(book, j), reserve, max_no + 1))
        except Exception as e:
            import traceback
            log(f"[गलती] {j} की तैयारी: {traceback.format_exc()[-600:]}")      # पूरी जगह लॉग में दिखे
            report.fail(j, 0, str(e))
    if not jobs:
        _manual_step(book, a, slot, slot_idx, month, used, report)
        alerted = _notify_emails(report, book, slot, events)
        alerted = _progress_alert(report) or alerted
        report.emit()
        return alerted

    log(f"स्लॉट {slot} | मोड={a.mode} | जर्नल: " + ", ".join(f"{j}={len(g)} ड्राफ़्ट" for j, g, *_ in jobs))
    deadline = time.time() + config.MAX_RUN_MINUTES * 60
    with ThreadPoolExecutor(max_workers=len(jobs)) as ex:    # तीनों जर्नल एक साथ (अलग अकाउंट, अलग थ्रेड)
        futs = [ex.submit(journal_worker, j, g, a.mode, slot, month, report, deadline, h, sl, accs,
                          sheets.open_book, sheets, safety, delivery, accounts, slot_idx, rsv, first)
                for j, g, h, sl, accs, rsv, first in jobs]
        for f in futs:
            f.result()
    _manual_step(book, a, slot, slot_idx, month, used, report)
    alerted = _notify_emails(report, book, slot, events)
    alerted = _progress_alert(report) or alerted
    report.emit()
    return alerted


def _manual_drafts(book, slot, slot_idx, month, journals, used, report) -> None:
    """हर स्लॉट के बाद, किसी भी हाल में: हर जर्नल के MANUAL_DRAFTS EXTRA ड्राफ़्ट सिर्फ़ बनाओ (भेजो नहीं) — आप हाथ से भेजेंगे।
    मुख्य भेजना पूरा हुआ/अधूरा रहा/रुका — इससे कोई फ़र्क़ नहीं (सिर्फ़ IMAP से ड्राफ़्ट सेव, SMTP भेजना नहीं)।
    तय ID न चले तो उसी जर्नल की दूसरी Active ID के Drafts में। नई ईमेल कम हों तो पुरानी भी उठती हैं।
    Batch_ID = MANUAL_… (स्लॉट की गिनती में नहीं जुड़ते); उसी स्लॉट में दोबारा रन हो तो बचे हुए ही बनते हैं।"""
    from core import accounts, delivery, guard, matter, safety, sheets, subjects
    hhmm = slot.replace(":", "")
    kind, slot_lbl = "MANUAL", slot
    for j in journals:
        try:
            have, mx = sheets.done_drafts(book, j, slot, kind="MANUAL")
            n = config.MANUAL_DRAFTS - have
            if n <= 0:
                log(f"  ✋ {j} [{slot_lbl}]: हाथ वाले {have} ड्राफ़्ट आज इस स्लॉट के बन चुके")
                continue
            accs = accounts.load(book, j)
            want_id = config.slot_account(slot_idx, j)
            acc = next((x for x in accs if want_id and x.email.lower() == want_id.lower() and not x.disabled), None)
            if acc is None:
                acc = next((x for x in accs if not x.disabled), None)
                if acc is None:
                    report.note(f"✋ {j} [{slot_lbl}]: कोई Active ID नहीं मिली — हाथ वाले ड्राफ़्ट नहीं बन सके")
                    continue
                report.note(f"✋ {j} [{slot_lbl}]: तय ID ({want_id}) नहीं चली — हाथ वाले ड्राफ़्ट {acc.email} के Drafts में बने (सिर्फ़ ड्राफ़्ट, भेजा नहीं)")
            html = matter.load(book, j, month)[0]
            if (bad := safety.matter_problems(html, j, month)):
                report.note(f"✋ {j} [{slot_lbl}]: matter अस्वीकृत — हाथ वाले ड्राफ़्ट नहीं बने: {'; '.join(bad)[:150]}")
                continue
            subj_list = subjects.load(book, j, month)
            want = n * config.EMAILS_PER_DRAFT
            pend = _pick_verified(book, sheets, j, want, used, report)
            if len(pend) < want and config.RECYCLE:          # नई ईमेल कम हों तो भी ड्राफ़्ट न छूटें: पुरानी उठाओ
                try:
                    again = sheets.recycle_emails(book, j, want - len(pend), used)
                    bad = guard.preflight([r["Email"] for r in again]) if (again and config.PREFLIGHT) else {}
                    pend = pend + [r for r in again if r["Email"] not in bad]
                except Exception as e:
                    report.note(f"✋ {j} [{slot_lbl}]: पुरानी ईमेल उठाने में गलती ({str(e)[:60]})")
            grps = safety.chunk(pend)
            if not grps:
                report.note(f"✋ {j} [{slot_lbl}]: हाथ वाले ड्राफ़्ट के लिए पूरी 50 ईमेल नहीं मिलीं — शीट में नई ईमेल जोड़ें")
                continue
            base = (config.now_ist_dt().toordinal() * 20 + slot_idx * 5 + 100) % len(subj_list)
            made = 0
            for i, grp in enumerate(grps):
                no = mx + 1 + i
                emails = [r["Email"].strip() for r in grp]
                rows = [r["_row"] for r in grp]
                batch = f"{kind}_{j}_{hhmm}_{no:02d}"
                sheets.update_status(book, j, rows, config.ST_SENDING, batch, config.now_ist())
                frm = config.from_for_draft(j, acc.email, i)
                try:
                    res = delivery.deliver(acc, emails, subj_list[(base + i) % len(subj_list)], html, "draft", from_addr=frm)
                except Exception as e:
                    res = delivery.Result("unknown", note=f"अनपेक्षित गलती: {str(e)[:100]}")
                ok_n, bad_n = _apply(book, sheets, j, rows, emails, res, "draft", batch)
                log(f"  ✋ {j} {batch} | {acc.email} | From {res.from_used or frm} | सिर्फ़ ड्राफ़्ट | {res.outcome} ({ok_n} ईमेल) {res.note}")
                if res.outcome == "done":
                    made += 1
                else:
                    report.note(f"✋ {j} [{slot_lbl}]: हाथ वाला ड्राफ़्ट {no} नहीं बना ({res.outcome}: {res.note[:80]})")
                    break
            if made:
                report.note(f"✋ {j} [{slot_lbl}]: {acc.email} के Drafts में {made} हाथ से भेजने वाले ड्राफ़्ट तैयार (50-50 ईमेल, भेजे नहीं गए)")
        except Exception as e:
            report.note(f"✋ {j} [{slot_lbl}]: हाथ वाले ड्राफ़्ट में गलती ({str(e)[:80]}) — मुख्य काम पर असर नहीं")


def _manual_step(book, a, slot, slot_idx, month, used, report) -> None:
    """इस स्लॉट के हाथ वाले ड्राफ़्ट + आज के पिछले स्लॉट के जो छूट गए हों वे भी (जो बन चुके उन्हें दोहराता नहीं)।"""
    _MANUAL_RAN["v"] = True
    if a.mode == "send" and config.MANUAL_DRAFTS > 0 and not config.DRY_RUN:
        js = [a.journal] if a.journal else config.JOURNALS
        for k in range(slot_idx + 1):
            try:
                _manual_drafts(book, config.SLOTS[k], k, month, js, used, report)
            except Exception as e:
                log(f"  ✋ हाथ वाले ड्राफ़्ट में गलती: {str(e)[:100]}")
        from core import sheets                              # अंतिम जाँच: इस स्लॉट के हर जर्नल के हाथ वाले ड्राफ़्ट गिनकर रिपोर्ट में साफ़ लिखो
        for j in js:
            try:
                have, _mx = sheets.done_drafts(book, j, slot, kind="MANUAL")
            except Exception:
                continue
            if have >= config.MANUAL_DRAFTS:
                report.note(f"✋✅ {j} [{slot}]: हाथ वाले {have}/{config.MANUAL_DRAFTS} ड्राफ़्ट तैयार")
            else:
                report.alert(f"{j} [{slot}]: हाथ वाले ड्राफ़्ट सिर्फ़ {have}/{config.MANUAL_DRAFTS} बने — कारण '✋' वाली लाइनों में")


_MANUAL_RAN = {"v": False}


def _manual_fallback(book, a) -> None:
    """मुख्य भेजना बीच में टूट गया (गलती/रुकावट) तो भी हाथ वाले ड्राफ़्ट बनाओ — वही स्लॉट-विंडो नियम, वही जाँच (जो बन चुके दोहराएँगे नहीं)।"""
    from core import report as rep
    slot = (a.slot or "").strip()
    now_hm = config.now_ist_dt().strftime("%H:%M")
    slot = config.norm_slot(slot) if slot else now_hm
    if slot not in config.SLOTS:
        slot = config.slot_for_time(slot)[0]
    idx = config.SLOTS.index(slot)
    month = config.month_label()
    report = rep.Report(a.mode, slot, month)
    report.note("⚠️ मुख्य भेजना बीच में टूट गया था — हाथ वाले ड्राफ़्ट अलग से बनाए गए")
    _manual_step(book, a, slot, idx, month, set(), report)
    report.emit()


EXPECT_CONFIG = "2027-01-02-AL"     # इस main.py के साथ चलने वाली config.py का वर्ज़न (दोनों फ़ाइलें हमेशा एक साथ बदलती हैं)


def _settings_audit() -> list[str]:
    """GitHub Variables में जो सेटिंग डिफ़ॉल्ट से बदली हुई मिलीं (सिर्फ़ config.py में पहचानी गई, गुप्त नाम छोड़कर) — ताकि कोई भूली हुई Variable चुपचाप सिस्टम न बदले।"""
    import re as _re
    try:
        src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.py"), encoding="utf-8").read()
    except OSError:
        return []
    out = []
    for name in sorted(set(_re.findall(r'os\.getenv\("([A-Z0-9_]+)"', src))):
        if any(k in name for k in ("PASS", "SECRET", "TOKEN", "KEY", "CRED", "SHEET")):
            continue
        v = os.environ.get(name, "")
        if v.strip():
            out.append(f"{name}={v.strip()[:40]}")
    return out


def _version_check():
    """हर रन की शुरुआत में वर्ज़न + ज़रूरी फ़ाइलों की मौजूदगी — पुरानी/गायब फ़ाइल तुरंत दिखे।"""
    import hashlib
    base = os.path.dirname(os.path.abspath(__file__))
    need = ["config.py", "core/sheets.py", "core/subjects.py", "core/safety.py", "core/delivery.py", "core/draft_imap.py",
            "core/send_smtp.py", "core/bounce.py", "core/matter.py", "core/richtext.py"]
    parts, missing = [], []
    for f in need:
        fp = os.path.join(base, f)
        if os.path.exists(fp):
            parts.append(f"{f.split('/')[-1]}:{hashlib.md5(open(fp,'rb').read()).hexdigest()[:5]}")
        else:
            missing.append(f)
    log(f"वर्ज़न {getattr(config, 'VERSION', 'पुराना config')} | " + " ".join(parts))
    log(f"स्लॉट समय (तय): {', '.join(config.SLOTS)}")
    if getattr(config, "SLOT_TIMES_IGNORED", ""):
        log(f"⚠️ GitHub Variable SLOT_TIMES='{config.SLOT_TIMES_IGNORED}' भरा मिला — अनदेखा किया। स्लॉट तय 06/08/10/12 ही रहेंगे। Variable हटा दें।")
    if missing:
        log(f"[गलती] ये फ़ाइलें repo में नहीं मिलीं: {', '.join(missing)}")
    have = getattr(config, "VERSION", "")
    if have != EXPECT_CONFIG:                                # आधी-अधूरी अपलोड: main.py नई और config.py पुरानी (या उल्टा) → कुछ भेजने से पहले रोको
        log(f"[रोका] main.py (चाहिए config {EXPECT_CONFIG}) और config.py ({have or 'पुरानी'}) अलग वर्ज़न की हैं — कुछ नहीं भेजा। दोनों फ़ाइलें एक ही zip से डालकर दोबारा चलाएँ।")
        raise SystemExit(1)
    changed = _settings_audit()
    if changed:
        log("⚠️ GitHub Variables से डिफ़ॉल्ट बदली सेटिंग्स: " + ", ".join(changed) + "  (ये आपने जानबूझकर रखी हों तभी; वरना हटा दें)")
    if os.environ.get("GITHUB_EVENT_NAME") == "schedule" and os.environ.get("AUTO_RUN") != "1":
        log("[रोका] यह GitHub schedule से अपने-आप शुरू हुआ रन है और AUTO_RUN=1 नहीं — कुछ नहीं भेजा।")
        raise SystemExit(0)


def main():
    a = parse()
    if a.dry_run:
        os.environ["DRY_RUN"] = "1"
        config.DRY_RUN = True
    from core import sheets
    _version_check()
    book = sheets.open_book()
    if a.verify:
        run_verify(book)
    elif a.test_check:
        run_test_check(book)
    elif a.bounce:
        from core import bounce
        bounce.run(book, log)
    else:
        crashed, alerted = None, False
        try:
            alerted = run_slot(book, a)
        except Exception as e:                               # मुख्य भेजने में कुछ भी टूटे — हाथ वाले ड्राफ़्ट फिर भी बनें, फिर गलती दिखाओ
            crashed = e
            log(f"[गलती] स्लॉट रन बीच में टूटा: {str(e)[:200]}")
        if not _MANUAL_RAN["v"]:
            try:
                _manual_fallback(book, a)
            except Exception as e:
                log(f"  ✋ हाथ वाले ड्राफ़्ट (बैकअप) में गलती: {str(e)[:100]}")
        if crashed is not None:
            raise crashed
        if alerted and config.RECYCLE_NOTIFY_FAIL and not config.DRY_RUN:
            log("[सूचना] शीट में ईमेल कम/ख़त्म थीं — मेल भेजना पूरा हुआ; रन जानबूझकर Failed दिखाया जा रहा है ताकि GitHub आपको ईमेल/नोटिफ़िकेशन भेजे (बंद करने के लिए Variable RECYCLE_NOTIFY_FAIL=0)।")
            raise SystemExit(1)


if __name__ == "__main__":
    main()
