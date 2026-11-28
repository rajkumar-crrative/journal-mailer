"""Hostinger अकाउंट: शीट से Active सूची + env से पासवर्ड + round-robin (स्लॉट के हिसाब से शुरुआत)।"""
import itertools
from dataclasses import dataclass

import config
from core import sheets


@dataclass
class Account:
    journal: str
    email: str
    password: str
    sent: int = 0


def load(book, journal: str) -> list[Account]:
    rows = [r for r in sheets.active_rows(book, config.TAB_ACCOUNTS)
            if str(r.get("Journal_Category", "")).strip().upper() == journal]
    accs = []
    for r in rows[: config.ACCOUNT_COUNT[journal]]:
        email = str(r["Hostinger_Email_ID"]).strip()
        accs.append(Account(journal, email, config.account_password(journal, email)))
    if not accs:
        raise RuntimeError(f"{journal}: कोई Active अकाउंट नहीं")
    return accs


def rotator(accs: list[Account], start: int = 0):
    """हर स्लॉट पर अलग अकाउंट से शुरू, ताकि दिनभर भार बराबर बँटे।"""
    return itertools.islice(itertools.cycle(accs), start % len(accs), None)
