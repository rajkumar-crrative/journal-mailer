"""Send मोड: SMTP से 1-to-1 ईमेल।"""
import smtplib
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

import config


def build_message(sender: str, to: str, subject: str, html: str) -> EmailMessage:
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = sender, to, subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=sender.split("@")[-1])
    msg.set_content("Please view this message in an HTML-enabled email client.")
    msg.add_alternative(html, subtype="html")
    return msg


class Sender:
    def __init__(self, account):
        self.acc, self.conn = account, None

    def __enter__(self):
        if not config.DRY_RUN:
            self.conn = smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORT, timeout=60)
            self.conn.login(self.acc.email, self.acc.password)
        return self

    def __exit__(self, *exc):
        if self.conn:
            try:
                self.conn.quit()
            except Exception:
                pass

    def send_one(self, to: str, subject: str, html: str) -> EmailMessage:
        msg = build_message(self.acc.email, to, subject, html)
        if not config.DRY_RUN:
            self.conn.send_message(msg)
        return msg
