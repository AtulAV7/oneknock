"""The SMTP sender, against a small fake server on this machine. Nothing leaves it."""
import smtplib
import socket
import threading

import pytest

from oneknock.mail import smtp_mailer


def test_a_password_is_never_sent_without_encryption():
    heard = []
    srv = socket.create_server(("127.0.0.1", 0))

    def serve():
        c, _ = srv.accept()
        with c, c.makefile("rb") as f:
            c.sendall(b"220 fake\r\n")
            for line in f:
                heard.append(line)
                c.sendall(b"221 bye\r\n" if line.upper().startswith(b"QUIT") else b"250 fake\r\n")   # no STARTTLS offered
    t = threading.Thread(target=serve, daemon=True)
    t.start()
    send = smtp_mailer(f"smtp://user:hunter2@127.0.0.1:{srv.getsockname()[1]}", "OneKnock <login@example.com>")
    with pytest.raises(smtplib.SMTPNotSupportedError):
        send("asha.rao@example.org", "Hello", "Hi")
    t.join(5)
    srv.close()
    said = b"".join(heard).upper()
    assert b"EHLO" in said and b"AUTH" not in said and b"MAIL FROM" not in said


def test_bad_settings_stop_the_server_from_starting():
    for url, sender in (("http://mail.example.com", "a@example.com"), ("smtps://mail.example.com", "")):
        with pytest.raises(SystemExit):
            smtp_mailer(url, sender)


def test_a_password_that_breaks_the_address_in_two_is_caught_at_the_start():
    """A "/" or "#" in the password that isn't percent-encoded used to start fine and fail on every email."""
    for url in ("smtp://apikey:abc/def+ghi@mail.example.com:587", "smtp://apikey:abc#def@mail.example.com",
                "smtp://user:pass@mail.example.com:notaport"):
        with pytest.raises(SystemExit, match="percent-encode"):
            smtp_mailer(url, "OneKnock <login@example.com>")
    assert callable(smtp_mailer("smtps://user:p%2Fw@mail.example.com", "login@example.com").check)


def test_the_check_at_the_start_signs_in_and_sends_nothing():
    heard = []
    srv = socket.create_server(("127.0.0.1", 0))

    def serve():
        c, _ = srv.accept()
        with c, c.makefile("rb") as f:
            c.sendall(b"220 fake\r\n")
            for line in f:
                heard.append(line)
                c.sendall(b"221 bye\r\n" if line.upper().startswith(b"QUIT") else b"250 fake\r\n")
    t = threading.Thread(target=serve, daemon=True)
    t.start()
    send = smtp_mailer(f"smtp://user:hunter2@127.0.0.1:{srv.getsockname()[1]}", "OneKnock <login@example.com>")
    with pytest.raises(smtplib.SMTPNotSupportedError):       # this fake offers no encryption: the check says so
        send.check()
    t.join(5)
    srv.close()
    assert b"MAIL FROM" not in b"".join(heard).upper()
