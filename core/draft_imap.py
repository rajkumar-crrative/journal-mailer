"""Draft मोड: IMAP से Drafts फ़ोल्डर में 50-ईमेल ड्राफ़्ट (प्राप्तकर्ता BCC में, TO में भेजने वाला अकाउंट)।"""
import imaplib
import re
import time
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

import config
from core import textutil


def build_message(sender: str, recipients: list[str], subject: str, html: str) -> EmailMessage:
    msg = EmailMessage()
    msg["From"], msg["To"] = sender, sender
    msg["Bcc"] = ", ".join(recipients)
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=sender.split("@")[-1])
    msg.set_content(textutil.html_to_text(html))
    msg.add_alternative(html, subtype="html")
    return msg


def _q(name: str) -> str:
    return f'"{name}"' if " " in name else name


def _find_folder(imap, special_flag: str, fallback: str) -> str:
    """IMAP LIST से Drafts/Sent फ़ोल्डर का असली नाम (\\Drafts / \\Sent फ़्लैग से)।"""
    try:
        _, data = imap.list()
        for line in data or []:
            s = line.decode("utf-8", "ignore") if isinstance(line, bytes) else str(line)
            if special_flag.lower() in s.lower():
                m = re.search(r'"([^"]+)"\s*$', s) or re.search(r"(\S+)\s*$", s)
                if m:
                    return m.group(1)
    except Exception:
        pass
    return fallback


def _append(imap, folder: str, flags: str, msg: EmailMessage) -> bool:
    date = imaplib.Time2Internaldate(time.time())
    typ, _ = imap.append(_q(folder), flags, date, msg.as_bytes())
    if typ == "OK":
        return True
    imap.create(_q(folder))                      # फ़ोल्डर न हो तो बनाकर दोबारा
    typ, _ = imap.append(_q(folder), flags, date, msg.as_bytes())
    return typ == "OK"


def create_draft(account, recipients: list[str], subject: str, html: str) -> None:
    if config.DRY_RUN:
        return
    msg = build_message(account.email, recipients, subject, html)
    with imaplib.IMAP4_SSL(config.IMAP_HOST, config.IMAP_PORT) as imap:
        imap.login(account.email, account.password)
        folder = _find_folder(imap, r"\Drafts", config.DRAFTS_FOLDER)
        if not _append(imap, folder, r"(\Draft)", msg):
            raise RuntimeError(f"IMAP ड्राफ़्ट सेव विफल: {folder}")


def save_to_sent(account, msg: EmailMessage) -> bool:
    """भेजे गए ईमेल की कॉपी Sent फ़ोल्डर में (विफल हो तो सिर्फ़ False; भेजना नहीं रुकता)।"""
    if config.DRY_RUN:
        return True
    try:
        with imaplib.IMAP4_SSL(config.IMAP_HOST, config.IMAP_PORT) as imap:
            imap.login(account.email, account.password)
            folder = _find_folder(imap, r"\Sent", config.SENT_FOLDER)
            return _append(imap, folder, r"(\Seen)", msg)
    except Exception:
        return False
