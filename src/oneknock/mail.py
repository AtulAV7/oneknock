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
    try:
        port = u.port          # a password with a "/" or "#" that isn't percent-encoded breaks the address in two
        host = u.hostname
    except ValueError:
        port = host = None
    if u.scheme not in ("smtp", "smtps") or not host or "@" not in address or (u.path not in ("", "/")) or u.fragment:
        raise SystemExit("ONEKNOCK_SMTP_URL must be smtp:// or smtps:// with a host (percent-encode any special "
                         "character in the user name and password), and ONEKNOCK_MAIL_FROM an address")

    def connect():
        tls = ssl.create_default_context()
        if u.scheme == "smtps":
            s = smtplib.SMTP_SSL(host, port or 465, timeout=20, context=tls)
        else:
            s = smtplib.SMTP(host, port or 587, timeout=20)
        try:
            if u.scheme == "smtp":
                s.starttls(context=tls)
            if u.username:
                s.login(unquote(u.username), unquote(u.password or ""))
        except BaseException:
            s.close()
            raise
        return s

    def check():
        """Connect, encrypt and sign in, and send nothing."""
        with connect():
            pass

    def send(to: str, subject: str, text: str):
        m = EmailMessage()
        m["From"], m["To"], m["Subject"] = sender, to, subject
        m["Date"], m["Message-ID"] = formatdate(), make_msgid(domain=address.split("@")[1])
        m["Auto-Submitted"] = "auto-generated"
        m.set_content(text)
        with connect() as s:
            s.send_message(m)
    send.check = check
    return send


def console_mailer(to: str, subject: str, text: str):
    """For trying it on one machine: the email is printed where the server runs."""
    print(f"\n--- email to {to}: {subject}\n{text}\n---", flush=True)
