"""Sending the two emails this product sends (a sign-in code, an invitation) through any SMTP provider.

  ONEKNOCK_SMTP_URL    smtp://user:password@host:587 (STARTTLS is required) or smtps://user:password@host:465
                       percent-encode special characters in the user and password
  ONEKNOCK_MAIL_FROM   for example  OneKnock <login@example.com>
"""
from __future__ import annotations

import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid, parseaddr
from urllib.parse import unquote, urlparse


def smtp_mailer(url: str, sender: str):
    u = urlparse(url)
    address = parseaddr(sender)[1]
    if u.scheme not in ("smtp", "smtps") or not u.hostname or "@" not in address:
        raise SystemExit("ONEKNOCK_SMTP_URL must be smtp:// or smtps:// with a host, and ONEKNOCK_MAIL_FROM an address")

    def send(to: str, subject: str, text: str):
        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = sender, to, subject
        m["Date"], m["Message-ID"] = formatdate(), make_msgid(domain=address.split("@")[1])
        m["Auto-Submitted"] = "auto-generated"
        m.set_content(text)
        tls = ssl.create_default_context()
        if u.scheme == "smtps":
            s = smtplib.SMTP_SSL(u.hostname, u.port or 465, timeout=20, context=tls)
        else:
            s = smtplib.SMTP(u.hostname, u.port or 587, timeout=20)
        with s:
            if u.scheme == "smtp":
                s.starttls(context=tls)
            if u.username:
                s.login(unquote(u.username), unquote(u.password or ""))
            s.send_message(m)
    return send


def console_mailer(to: str, subject: str, text: str):
    """For trying it on one machine: the email is printed where the server runs."""
    print(f"\n--- email to {to}: {subject}\n{text}\n---", flush=True)
