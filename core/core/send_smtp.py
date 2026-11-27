"""Send मोड: SMTP से 1-to-1 ईमेल।"""
import smtplib
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

import config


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

    def send_one(self, to: str, subject: str, html: str) -> None:
        if config.DRY_RUN:
            return
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = self.acc.email, to, subject
        msg["Date"] = formatdate(localtime=True)
        msg["Message-ID"] = make_msgid(domain=self.acc.email.split("@")[-1])
        msg.set_content("Please view this message in an HTML-enabled email client.")
        msg.add_alternative(html, subtype="html")
        self.conn.send_message(msg)
