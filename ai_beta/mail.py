"""Sending the notices about a request (V53): through the email service whose key is set, after the request that
caused them is done. A notice that cannot be sent is logged, without its address or its words, and never fails or
slows what the person did. Sign-in codes do not go through here: they are sent while the person waits, and a
failure there is told to them (accounts.send_email)."""
import logging, os, threading

import requests

log = logging.getLogger("huequote.mail")
URL = "https://api.resend.com/emails"
background = True      # the checks turn this off, so what was sent can be read as soon as the request answers


def ready():
    return bool(os.getenv("EMAIL_KEY", "").strip() and os.getenv("EMAIL_FROM", "").strip())


def post(to, subject, text, html=None):
    """One email to the service. Answers the service's status code."""
    body = {"from": os.getenv("EMAIL_FROM", "").strip(), "to": [to], "subject": subject, "text": text}
    if html:
        body["html"] = html
    return requests.post(URL, headers={"Authorization": "Bearer " + os.getenv("EMAIL_KEY", "").strip()}, json=body, timeout=10).status_code


def _work(messages):
    for m in messages:
        try:
            code = post(m["to"], m["subject"], m["text"], m.get("html"))
            if code >= 300:
                log.warning("a notice was not sent: the email service answered %s", code)
        except Exception:      # nothing here may reach the person whose request this was
            log.warning("a notice was not sent: the email service could not be reached")


def send_all(messages):
    """Send these, each a dict of to, subject, text and html. Call it after the database work is committed."""
    messages = [m for m in messages if m and m.get("to")]
    if not messages or not ready():
        return
    if background:
        threading.Thread(target=_work, args=(messages,), daemon=True).start()
    else:
        _work(messages)
