"""Draft मोड: IMAP से Drafts फ़ोल्डर में 50-ईमेल ड्राफ़्ट (BCC में)।"""
import imaplib
import time
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

import config


def build_message(sender: str, recipients: list[str], subject: str, html: str) -> EmailMessage:
    msg = EmailMessage()
    msg["From"], msg["To"] = sender, sender
    msg["Bcc"] = ", ".join(recipients)
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=sender.split("@")[-1])
    msg.set_content("Please view this message in an HTML-enabled email client.")
    msg.add_alternative(html, subtype="html")
    return msg


def create_draft(account, recipients: list[str], subject: str, html: str) -> None:
    if config.DRY_RUN:
        return
    msg = build_message(account.email, recipients, subject, html)
    with imaplib.IMAP4_SSL(config.IMAP_HOST, config.IMAP_PORT) as imap:
        imap.login(account.email, account.password)
        typ, _ = imap.append(config.DRAFTS_FOLDER, r"(\Draft)",
                             imaplib.Time2Internaldate(time.time()), msg.as_bytes())
        if typ != "OK":
            raise RuntimeError(f"IMAP append विफल: {typ}")


def save_to_sent(account, msg: EmailMessage) -> bool:
    """भेजे गए ईमेल की कॉपी IMAP Sent फ़ोल्डर में (विफल हो तो सिर्फ़ False, भेजना नहीं रुकता)।"""
    if config.DRY_RUN:
        return True
    try:
        with imaplib.IMAP4_SSL(config.IMAP_HOST, config.IMAP_PORT) as imap:
            imap.login(account.email, account.password)
            typ, _ = imap.append(config.SENT_FOLDER, r"(\Seen)",
                                 imaplib.Time2Internaldate(time.time()), msg.as_bytes())
            return typ == "OK"
    except Exception:
        return False
