"""Google Sheets (gspread) रैपर।"""
import json
import os
import gspread
from google.oauth2.service_account import Credentials

import config

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]


def get_client() -> gspread.Client:
    if config.CREDENTIALS_JSON:
        info = json.loads(config.CREDENTIALS_JSON)
        creds = Credentials.from_service_account_info(info, scopes=SCOPES)
    elif os.path.exists(config.CREDENTIALS_FILE):
        creds = Credentials.from_service_account_file(config.CREDENTIALS_FILE, scopes=SCOPES)
    else:
        raise FileNotFoundError("credentials.json या GOOGLE_CREDENTIALS_JSON चाहिए")
    return gspread.authorize(creds)


def open_book(client=None):
    client = client or get_client()
    if config.SHEET_ID:
        return client.open_by_key(config.SHEET_ID)
    return client.open(config.SHEET_NAME)


def records(book, tab: str) -> list[dict]:
    rows = book.worksheet(tab).get_all_records(default_blank="")
    for i, r in enumerate(rows, start=2):
        r["_row"] = i
    return rows


def journal_of_batch(batch_id: str):
    parts = str(batch_id).split("_")
    return parts[1].upper() if len(parts) > 1 and parts[1].upper() in config.JOURNALS else None


def pending_emails(book, journal: str, limit: int) -> list[dict]:
    tab = config.EMAIL_TAB_FOR[journal]
    out = []
    for r in records(book, tab):
        if str(r.get("Status", "")).strip() != config.ST_PENDING or not r.get("Email"):
            continue
        if tab == config.TAB_ARP_RPA and journal_of_batch(r.get("Batch_ID", "")) not in (None, journal):
            continue
        out.append(r)
        if len(out) >= limit:
            break
    return out


def update_status(book, journal: str, rows: list[int], status: str,
                  batch_id: str = "", sent_time: str = "") -> None:
    if not rows:
        return
    ws = book.worksheet(config.EMAIL_TAB_FOR[journal])
    data = [{"range": f"B{r}:D{r}", "values": [[status, batch_id, sent_time]]} for r in rows]
    ws.batch_update(data, value_input_option="USER_ENTERED")


def active_rows(book, tab: str) -> list[dict]:
    return [r for r in records(book, tab) if str(r.get("Active", "")).strip().lower() == "yes"]
