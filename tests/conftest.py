"""For every check: no email ever leaves a test. What the app would have sent is collected in `outbox`, in order,
and sent right away instead of in the background, so it can be read as soon as a request answers."""
import os, sys
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ai_beta import mail

REAL_POST = mail.post      # the one that talks to the email service, for the check of what it says to it


@pytest.fixture(autouse=True)
def outbox(monkeypatch):
    sent = []

    def post(to, subject, text, html=None):
        sent.append({"to": to, "subject": subject, "text": text, "html": html})
        return 200
    monkeypatch.setattr(mail, "post", post)
    monkeypatch.setattr(mail, "background", False)
    return sent
