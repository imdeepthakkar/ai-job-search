#!/usr/bin/env python3
"""Send job application follow-up emails via SMTP using .env or environment variables.

Zero third-party dependencies (stdlib only: smtplib, ssl, email).
Dry-run by default; pass --send to actually transmit emails.

Required variables (in environment or .env at repo root):
  SMTP_HOST=smtp.gmail.com
  SMTP_PORT=587
  SMTP_USER=your.email@gmail.com
  SMTP_PASSWORD=your-app-password
Optional:
  SMTP_FROM=your.email@gmail.com

Usage examples:
  python tools/send_email.py --check
  python tools/send_email.py --batch emails.json          # dry-run preview
  python tools/send_email.py --batch emails.json --send   # send all emails
  python tools/send_email.py --to a@b.com --subject "Hi" --body "Hello" --send
"""

import argparse
import json
import mimetypes
import os
import smtplib
import ssl
import sys
from email.message import EmailMessage
from pathlib import Path
from typing import Dict, List, Optional


REPO_ROOT = Path(__file__).resolve().parent.parent


def load_dotenv(env_path: Path) -> None:
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def get_smtp_config() -> Dict[str, str]:
    load_dotenv(REPO_ROOT / ".env")
    cfg = {
        "host": os.environ.get("SMTP_HOST", "smtp.gmail.com").strip(),
        "port": os.environ.get("SMTP_PORT", "587").strip(),
        "user": os.environ.get("SMTP_USER", "").strip(),
        "password": os.environ.get("SMTP_PASSWORD", "").strip(),
        "from_addr": os.environ.get("SMTP_FROM", "").strip(),
    }
    if not cfg["from_addr"]:
        cfg["from_addr"] = cfg["user"]
    return cfg


def build_message(
    from_addr: str,
    to_addr: str,
    subject: str,
    body: str,
    attachments: Optional[List[str]] = None,
) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = from_addr
    msg["To"] = to_addr
    msg["Subject"] = subject
    msg.set_content(body)

    for att in attachments or []:
        path = Path(att)
        if not path.is_absolute():
            path = REPO_ROOT / path
        if not path.exists():
            raise FileNotFoundError(f"Attachment not found: {path}")
        ctype, _ = mimetypes.guess_type(str(path))
        maintype, subtype = (ctype or "application/octet-stream").split("/", 1)
        msg.add_attachment(
            path.read_bytes(),
            maintype=maintype,
            subtype=subtype,
            filename=path.name,
        )
    return msg


def send_messages(cfg: Dict[str, str], messages: List[EmailMessage]) -> None:
    port = int(cfg["port"])
    context = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(cfg["host"], port, context=context) as server:
            server.login(cfg["user"], cfg["password"])
            for msg in messages:
                server.send_message(msg)
                print(f"[SENT] {msg['To']} | {msg['Subject']}")
    else:
        with smtplib.SMTP(cfg["host"], port) as server:
            server.ehlo()
            server.starttls(context=context)
            server.ehlo()
            server.login(cfg["user"], cfg["password"])
            for msg in messages:
                server.send_message(msg)
                print(f"[SENT] {msg['To']} | {msg['Subject']}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Send emails via SMTP (.env configured).")
    parser.add_argument("--check", action="store_true", help="Check SMTP configuration without printing secrets.")
    parser.add_argument("--batch", help="Path to JSON file containing a list of {to, subject, body, attachments?}.")
    parser.add_argument("--to", help="Recipient email address (single email mode).")
    parser.add_argument("--subject", help="Email subject (single email mode).")
    parser.add_argument("--body", help="Email body text (single email mode).")
    parser.add_argument("--body-file", help="Read email body text from a UTF-8 file.")
    parser.add_argument("--attach", action="append", default=[], help="Attachment path (repeatable).")
    parser.add_argument("--send", action="store_true", help="Actually send emails (default is dry-run preview).")
    args = parser.parse_args()

    cfg = get_smtp_config()
    missing = [k for k in ("host", "port", "user", "password") if not cfg[k]]

    if args.check:
        print(f"SMTP_HOST: {cfg['host'] or '(missing)'}")
        print(f"SMTP_PORT: {cfg['port'] or '(missing)'}")
        print(f"SMTP_USER: {cfg['user'] or '(missing)'}")
        print(f"SMTP_PASSWORD: {'(set)' if cfg['password'] else '(missing)'}")
        print(f"SMTP_FROM: {cfg['from_addr'] or '(missing)'}")
        return 0 if not missing else 1

    items: List[Dict] = []
    if args.batch:
        batch_path = Path(args.batch)
        items = json.loads(batch_path.read_text(encoding="utf-8"))
        if not isinstance(items, list):
            print("Error: batch JSON must be a list of email objects.", file=sys.stderr)
            return 1
    elif args.to and args.subject and (args.body or args.body_file):
        body = args.body or Path(args.body_file).read_text(encoding="utf-8")
        items = [{"to": args.to, "subject": args.subject, "body": body, "attachments": args.attach}]
    else:
        parser.error("Provide --check, --batch <file>, or --to + --subject + (--body | --body-file).")

    messages = [
        build_message(
            from_addr=cfg["from_addr"] or "(SMTP_USER)",
            to_addr=it["to"],
            subject=it["subject"],
            body=it["body"],
            attachments=it.get("attachments", []),
        )
        for it in items
    ]

    if not args.send:
        print(f"DRY RUN: {len(messages)} email(s) prepared (pass --send to transmit):\n")
        for i, it in enumerate(items, 1):
            print(f"--- [{i}] To: {it['to']} | Subject: {it['subject']} ---")
            if it.get("attachments"):
                print(f"Attachments: {it['attachments']}")
            print(it["body"].strip() + "\n")
        return 0

    if missing:
        print(f"Error: missing required SMTP settings in environment or .env: {', '.join(missing)}", file=sys.stderr)
        return 1

    send_messages(cfg, messages)
    print(f"\nDone! Sent {len(messages)} email(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
