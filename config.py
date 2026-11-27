"""केंद्रीय सेटिंग्स। कोई secret यहाँ हार्डकोड नहीं — सब .env / GitHub Secrets से।"""
import os
from datetime import datetime
from zoneinfo import ZoneInfo

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

SHEET_ID = os.getenv("SHEET_ID", "")
SHEET_NAME = os.getenv("SHEET_NAME", "Hostinger_Email_Automation_System")
CREDENTIALS_FILE = os.getenv("GOOGLE_CREDENTIALS_FILE", "credentials.json")
CREDENTIALS_JSON = os.getenv("GOOGLE_CREDENTIALS_JSON", "")

TAB_ARP_RPA = "ARP_RPA_Emails"
TAB_PCR = "PCR_Emails"
TAB_ACCOUNTS = "Hostinger_Accounts"
TAB_MATTER = "Matter_Setup"
TAB_SUBJECTS = "Safe_Subject_Bank"
TAB_RULES = "Hostinger_Safety_Rules"
TAB_SLOTS = "Time_Slots_Schedule"

JOURNALS = ("IJRPA", "IJARP", "PCR")
EMAIL_TAB_FOR = {"IJRPA": TAB_ARP_RPA, "IJARP": TAB_ARP_RPA, "PCR": TAB_PCR}
ACCOUNT_COUNT = {"IJRPA": 3, "IJARP": 3, "PCR": 2}
PHARMA_ONLY_JOURNAL = "PCR"

ST_PENDING, ST_DRAFT, ST_SENT = "Pending", "Draft_Created", "Sent"
ST_FAILED, ST_SKIPPED = "Failed", "Skipped"

SLOTS = ("09:00", "12:00", "15:00", "18:00")
TZ = ZoneInfo(os.getenv("TZ_NAME", "Asia/Kolkata"))
EMAILS_PER_DRAFT = int(os.getenv("EMAILS_PER_DRAFT", 50))
DRAFTS_PER_SLOT = int(os.getenv("DRAFTS_PER_SLOT", 5))
DAILY_PER_ACCOUNT_MAX = int(os.getenv("DAILY_PER_ACCOUNT_MAX", 500))

DELAY_SEND = (int(os.getenv("DELAY_SEND_MIN", 20)), int(os.getenv("DELAY_SEND_MAX", 45)))
DELAY_DRAFT = (int(os.getenv("DELAY_DRAFT_MIN", 5)), int(os.getenv("DELAY_DRAFT_MAX", 15)))
DELAY_ACCOUNT_SWITCH = int(os.getenv("DELAY_ACCOUNT_SWITCH", 60))

IMAP_HOST, IMAP_PORT = "imap.hostinger.com", 993
SMTP_HOST, SMTP_PORT = "smtp.hostinger.com", 465
DRAFTS_FOLDER = os.getenv("DRAFTS_FOLDER", "INBOX.Drafts")

MODE = os.getenv("MODE", "draft").lower()
DRY_RUN = os.getenv("DRY_RUN", "0") == "1"


def month_label(now: datetime | None = None) -> str:
    """{MONTH} → 'November 2026'। MONTH_OVERRIDE env से बदला जा सकता है।"""
    override = os.getenv("MONTH_OVERRIDE")
    if override:
        return override
    now = now or datetime.now(TZ)
    return now.strftime("%B %Y")


def current_slot(now: datetime | None = None) -> str:
    env = os.getenv("SLOT")
    if env:
        if env not in SLOTS:
            raise ValueError(f"अमान्य SLOT: {env}")
        return env
    now = now or datetime.now(TZ)
    mins = now.hour * 60 + now.minute
    return min(SLOTS, key=lambda s: abs(int(s[:2]) * 60 - mins))


def account_password(journal: str, email: str) -> str:
    """editor@ijrpa.com → env PASS_IJRPA_EDITOR"""
    key = f"PASS_{journal.upper()}_{email.split('@')[0].upper()}"
    val = os.getenv(key)
    if not val:
        raise RuntimeError(f"Secret नहीं मिला: {key}")
    return val
DRAFTS_FOLDER = os.getenv("DRAFTS_FOLDER", "INBOX.Drafts")
SENT_FOLDER = os.getenv("SENT_FOLDER", "INBOX.Sent")
