"""Checks for free use: who may make AI requests without the access code, and how much.
On a throwaway database; no AI service is called (the gate is asked directly, as each route asks it)."""
import os, sys, time
import pytest
import sqlalchemy as sa

os.environ.setdefault("BETA_ACCESS_TOKEN", "t" * 32)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ai_beta import app as A
from ai_beta import match as M
from ai_beta import accounts as AC
from ai_beta import allow as AL

CODE = {"Authorization": "Bearer " + "t" * 32}
OWNER = {"Authorization": "Bearer owner-password-123"}
CLIENT = "1234-test.apps.googleusercontent.com"


@pytest.fixture
def c(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(tmp_path / "allow.db"))
    monkeypatch.setenv("BETA_ACCESS_TOKEN", "t" * 32); monkeypatch.setenv("ADMIN_PASSWORD", "owner-password-123")
    monkeypatch.setenv("GOOGLE_CLIENT_ID", CLIENT); monkeypatch.setenv("FREE_USE", "on")
    for name in ("FREE_ROOMS_VISITOR", "FREE_PICTURES_VISITOR", "FREE_ROOMS_ACCOUNT", "FREE_PICTURES_ACCOUNT", "FAL_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(AC, "google_claims", lambda cred: {"aud": CLIENT, "iss": "https://accounts.google.com", "exp": str(int(time.time()) + 600), "email": cred, "email_verified": "true", "sub": "g-" + cred, "given_name": "Dana"})
    M._engine = None; M._fails.clear(); AC._asks.clear()
    yield A.app.test_client()
    M._engine = None


def ask(kind, headers=None, ip="203.0.113.7", status=200):
    """What a route does: ask the gate, do its work (here: nothing), and let the reply be counted."""
    with A.app.test_request_context("/api/x", method="POST", headers={"X-Real-IP": ip, **(headers or {})}):
        no = AL.check(kind)
        if no is None:
            AL.settle(status)
        return no


def session(c, email, ip="203.0.113.7"):
    r = c.post("/api/account/google", json={"credential": email}, headers={"X-Real-IP": ip})
    return {"Authorization": "Bearer " + r.get_json()["session"]}


def count(key):
    with M.engine().connect() as conn:
        r = conn.execute(sa.select(AL.usage).where(AL.usage.c.key == key)).first()
    return None if r is None else (r.rooms, r.pictures)


def test_off_until_the_owner_turns_it_on_and_the_access_code_is_never_limited(c, monkeypatch):
    monkeypatch.delenv("FREE_USE")
    assert AL.on() is False and c.get("/healthz").get_json()["free"] is False
    for kind in ("segment", "empty", "scan", "picture", "light", "other"):
        assert ask(kind) == ("Private beta access token required", 401) and ask(kind, CODE) is None
    assert c.post("/api/segment", json={"consent": True}).status_code == 401 and c.get("/api/match/painters?zip=08520").status_code == 401      # the routes, as they always answered
    monkeypatch.setenv("FREE_USE", "on")
    assert AL.on() is True and c.get("/healthz").get_json()["free"] is True
    for _ in range(12):
        assert ask("segment", CODE) is None and ask("picture", CODE) is None and ask("other", CODE) is None
    with M.engine().connect() as conn:
        assert conn.execute(sa.select(sa.func.count()).select_from(AL.usage)).scalar() == 0                    # nothing is counted for the access code
    monkeypatch.delenv("DATABASE_URL"); M._engine = None
    assert AL.on() is False and ask("segment")[1] == 401                                                       # nowhere to count: no free use


def test_a_visitor_gets_one_room_and_one_ai_picture_with_their_follow_ups(c):
    assert ask("empty")[1] == 402 and ask("scan")[1] == 402                                                    # no room yet: nothing to follow up
    assert ask("segment") is None and count("ip:203.0.113.7") == (1, 0)                                        # a room: its outlines...
    assert ask("empty") is None and ask("scan") is None                                                        # ...its furniture-free picture and its size
    assert ask("empty") == ("That step goes with a room you open in this visit.", 402) and ask("scan")[1] == 402      # once each
    assert ask("picture") is None and count("ip:203.0.113.7") == (1, 1)                                        # an AI picture...
    assert ask("segment") is None and ask("empty") is None and count("ip:203.0.113.7") == (1, 1)               # ...whose outlines and furniture-free picture are part of it, not a second room
    assert ask("picture") == ("You have used your free AI picture. Sign in for 2 more, free. Colors and floors still change for free.", 402)
    assert ask("segment") == ("You have used your free room. Sign in for 2 more rooms, free.", 402)
    assert count("ip:203.0.113.7") == (1, 1) and ask("light") is None and ask("other")[1] == 401               # small steps are not counted; old routes stay behind the code
    assert ask("segment", ip="198.51.100.9") is None and count("ip:198.51.100.9") == (1, 0)                    # someone at another address has their own


def test_a_request_that_fails_is_not_counted(c):
    assert ask("segment", status=502) is None and count("ip:203.0.113.7") == (0, 0)
    assert ask("segment", status=200) is None and ask("picture", status=500) is None and count("ip:203.0.113.7") == (1, 0)
    assert ask("picture") is None and count("ip:203.0.113.7") == (1, 1)


def test_signing_in_adds_to_what_was_free_and_does_not_start_it_over(c):
    assert ask("segment") is None and ask("picture") is None                                                   # used as a visitor: 1 room, 1 picture
    dana = session(c, "dana@example.com")
    assert ask("picture", dana) is None                                                                        # the account starts from those: 3 in total, so two more of each
    uid = "u:1"
    assert count(uid) == (1, 2)
    assert ask("segment", dana) is None and ask("segment", dana) is None and count(uid) == (1, 2)              # (the outlines of the two AI pictures made so far: not rooms)
    assert ask("segment", dana) is None and ask("segment", dana) is None and count(uid) == (3, 2)
    assert ask("segment", dana) == ("You have used your 3 free rooms. More rooms are coming soon as a paid pack. The rooms you have opened still work.", 402)
    assert ask("picture", dana) is None and count(uid) == (3, 3)
    assert ask("picture", dana) == ("You have used your 3 free AI pictures. More are coming soon as a paid pack. Colors, floors and your price still work.", 402)
    eve = session(c, "eve@example.com", ip="198.51.100.9")                                                     # an account from a fresh address has all three
    for _ in range(3):
        assert ask("segment", eve, ip="198.51.100.9") is None
    assert ask("segment", eve, ip="198.51.100.9")[1] == 402 and count("u:2") == (3, 0)
    assert ask("segment", dana, ip="192.0.2.50") is None and count(uid) == (3, 3)                              # (the outlines of her last AI picture)
    assert ask("segment", dana, ip="192.0.2.50")[1] == 402                                                     # an account's count goes with it to any address


def test_what_is_sent_must_be_the_code_or_a_session(c):
    assert ask("segment", {"Authorization": "Bearer " + "w" * 32}) == ("Private beta access token required", 401)      # a mistyped access code is told so
    assert ask("segment", {"Authorization": "Bearer short"})[1] == 401 and count("ip:203.0.113.7") is None
    assert ask("light", {"Authorization": "Bearer"}) is None and ask("light", {"Authorization": "Bearer "}) is None      # the page's header with an empty code box: a visitor, not a wrong code
    dana = session(c, "dana@example.com")
    with M.engine().begin() as conn:
        conn.execute(AC.sessions.update().values(expires_at=M.now() - __import__("datetime").timedelta(minutes=1)))
    assert ask("segment", dana)[1] == 401                                                                      # a session that has run out


def test_the_free_amounts_are_settings(c, monkeypatch):
    monkeypatch.setenv("FREE_ROOMS_VISITOR", "2"); monkeypatch.setenv("FREE_PICTURES_VISITOR", "0"); monkeypatch.setenv("FREE_ROOMS_ACCOUNT", "junk"); monkeypatch.setenv("FREE_PICTURES_ACCOUNT", "-4")
    assert AL.limits("visitor") == (2, 0) and AL.limits("account") == (3, 0)
    assert ask("segment") is None and ask("picture") == ("You have used your free AI pictures. Colors and floors still change for free.", 402)
    monkeypatch.setenv("FREE_ROOMS_ACCOUNT", "2")
    assert ask("segment") is None and ask("segment") == ("You have used your free rooms. More are coming soon as a paid pack.", 402)      # signing in would add nothing: it is not offered


def test_the_address_is_the_one_the_host_saw(c):
    with A.app.test_request_context("/", headers={"X-Forwarded-For": "6.6.6.6, 203.0.113.7"}):
        assert AL.network() == "203.0.113.7"                                                                   # the last hop, not a list the caller can write
    with A.app.test_request_context("/", headers={"X-Forwarded-For": "6.6.6.6", "X-Real-IP": "203.0.113.8"}):
        assert AL.network() == "203.0.113.8"


def test_the_page_and_the_owner_can_see_the_count(c):
    assert c.get("/api/account/allowance", headers={"X-Real-IP": "203.0.113.7"}).get_json() == {"on": True, "who": "visitor", "rooms": [0, 1], "pictures": [0, 1], "visitor": [1, 1], "account": [3, 3], "pack": [0, 0], "pay": {"on": False}}      # (V58: nothing bought, nothing sold: tests/test_pay.py)
    ask("segment"); ask("picture"); ask("picture"); dana = session(c, "dana@example.com"); ask("segment", dana); ask("segment", dana)
    assert c.get("/api/account/allowance", headers={"X-Real-IP": "203.0.113.7"}).get_json()["rooms"] == [1, 1]
    mine = c.get("/api/account/allowance", headers=dana).get_json()
    assert mine["who"] == "account" and mine["rooms"] == [2, 3] and mine["pictures"] == [1, 3]
    assert c.get("/api/account/allowance", headers=CODE).get_json()["who"] == "code" and c.get("/api/account/allowance", headers={"Authorization": "Bearer " + "w" * 40}).get_json()["who"] == "none"
    assert c.get("/api/match/admin/free").status_code == 401
    seen = c.get("/api/match/admin/free", headers=OWNER).get_json()
    assert seen["on"] is True and seen["visitors"] == {"count": 1, "rooms": 1, "pictures": 1, "at_room_limit": 1, "at_picture_limit": 1, "stopped": 1}
    assert seen["accounts"] == {"count": 1, "rooms": 2, "pictures": 1, "at_room_limit": 0, "at_picture_limit": 0, "stopped": 0}


def test_the_routes_ask_the_gate(c, monkeypatch):
    v = {"X-Real-IP": "203.0.113.7"}
    assert c.post("/api/segment", json={"consent": True}, headers=v).status_code == 503                       # a visitor is let through to "not configured" (no AI key here), not turned away
    assert c.post("/api/edit", json={"consent": True, "empty": True}, headers=v).status_code == 402           # the furniture-free picture needs its room first
    assert c.post("/api/edit", json={"consent": True}, headers=v).status_code == 503 and c.post("/api/lab/finish", json={"consent": True}, headers=v).status_code == 503
    assert c.post("/api/retouch", json={"consent": True}, headers=v).status_code == 401                        # the older page's routes stay behind the access code
    assert c.get("/api/match/painters?zip=08520", headers=v).status_code == 200                                # looking up local pros is open to them
    assert count("ip:203.0.113.7") == (0, 0)                                                                   # nothing succeeded, so nothing was counted
    monkeypatch.setenv("FREE_PICTURES_VISITOR", "0")
    r = c.post("/api/lab/finish", json={"consent": True}, headers=v)
    assert r.status_code == 402 and "free AI pictures" in r.get_json()["error"]
