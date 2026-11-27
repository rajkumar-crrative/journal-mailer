"""सुरक्षा नियम: सब्जेक्ट जाँच, pharma-रूल, दैनिक सीमा, देरी।"""
import random
import re
import time

import config

BANNED_SUBJECT = re.compile(
    r"\b(free|urgent|no\s*apc|unsubscribe|guaranteed|act\s*now|winner|click\s*here)\b", re.I)
RAW_LINK = re.compile(r"(https?://|www\.|\b[\w-]+\.(com|org|net|in|edu)\b)", re.I)
PHARMA_WORDS = re.compile(
    r"\b(pharma\w*|medic\w*|clinical|drug\w*|therap\w*|patient\w*|dosage|pharmacol\w*)\b", re.I)


def subject_problems(subject: str, journal: str) -> list[str]:
    bad = []
    if BANNED_SUBJECT.search(subject):
        bad.append("प्रतिबंधित शब्द")
    if RAW_LINK.search(subject):
        bad.append("कच्चा लिंक/डोमेन")
    if "!" in subject or "$" in subject:
        bad.append("स्पैमी चिह्न")
    if len(subject) > 90 or len(subject) < 10:
        bad.append("लंबाई")
    if subject.isupper():
        bad.append("ALL CAPS")
    if journal != config.PHARMA_ONLY_JOURNAL and PHARMA_WORDS.search(subject):
        bad.append("pharmacy/medical सिर्फ़ PCR के लिए")
    return bad


def matter_problems(html: str, journal: str) -> list[str]:
    bad = []
    if journal != config.PHARMA_ONLY_JOURNAL and PHARMA_WORDS.search(re.sub(r"<[^>]+>", " ", html)):
        bad.append("matter में pharmacy/medical शब्द (सिर्फ़ PCR)")
    if re.search(r"unsubscribe", html, re.I):
        bad.append("'unsubscribe' शब्द")
    return bad


def chunk(emails: list, size: int | None = None) -> list[list]:
    size = size or config.EMAILS_PER_DRAFT
    return [emails[i:i + size] for i in range(0, len(emails), size)]


def within_daily_cap(sent_today: int, adding: int) -> bool:
    return sent_today + adding <= config.DAILY_PER_ACCOUNT_MAX


def pause(kind: str = "send") -> float:
    lo, hi = config.DELAY_SEND if kind == "send" else config.DELAY_DRAFT
    secs = random.uniform(lo, hi)
    if not config.DRY_RUN:
        time.sleep(secs)
    return secs
