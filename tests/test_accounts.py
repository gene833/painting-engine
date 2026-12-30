"""Checks for accounts: signing in with Google or an emailed code, sessions, and the projects and rooms a person keeps.
On a throwaway database, with Google and the email service stood in for."""
import base64, datetime, io, os, sys, time
import numpy as np
import pytest
import sqlalchemy as sa
from PIL import Image

os.environ.setdefault("BETA_ACCESS_TOKEN", "t" * 32)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ai_beta import app as A
from ai_beta import match as M
from ai_beta import accounts as AC

CLIENT = "1234-test.apps.googleusercontent.com"


def picture(size=(1600, 1200), kind="JPEG"):
    out = io.BytesIO()
    Image.fromarray(np.full(size[::-1] + (3,), (120, 140, 110), np.uint8)).save(out, kind)
    return "data:image/%s;base64,%s" % (kind.lower(), base64.b64encode(out.getvalue()).decode())


@pytest.fixture
def c(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(tmp_path / "accounts.db"))
    monkeypatch.setenv("GOOGLE_CLIENT_ID", CLIENT)
    monkeypatch.setenv("EMAIL_KEY", "email-key"); monkeypatch.setenv("EMAIL_FROM", "HueQuote <hello@example.com>")
    M._engine = None; AC._asks.clear()
    sent = []
    monkeypatch.setattr(AC, "send_email", lambda to, subject, body: sent.append((to, subject, body)))
    # Google's answer for a signed note: here the "note" is just the email, and Google vouches for it
    monkeypatch.setattr(AC, "google_claims", lambda cred: {"aud": CLIENT, "iss": "https://accounts.google.com", "exp": str(int(time.time()) + 600), "email": cred,
                                                             "email_verified": "true", "sub": "g-" + cred, "given_name": cred.split("@")[0].title()})
    client = A.app.test_client(); client.sent = sent
    yield client
    M._engine = None


def google(c, email, **more):
    r = c.post("/api/account/google", json={"credential": email, **more})
    assert r.status_code in (200, 201), r.get_json()
    return {"X-Account": r.get_json()["session"]}, r


def code_of(c):
    return c.sent[-1][1].rsplit(" ", 1)[1]


def test_what_is_switched_on_is_told_to_the_page_and_to_healthz(c, monkeypatch):
    assert c.get("/api/account/config").get_json() == {"google_client_id": CLIENT, "email": True, "ready": True}
    assert c.get("/healthz").get_json()["accounts"] == {"google": True, "email": True}
    monkeypatch.delenv("GOOGLE_CLIENT_ID"); monkeypatch.delenv("EMAIL_KEY")
    assert c.get("/api/account/config").get_json() == {"google_client_id": "", "email": False, "ready": False}
    assert c.post("/api/account/google", json={"credential": "a@example.com"}).status_code == 503 and c.post("/api/account/code", json={"email": "a@example.com"}).status_code == 503
    monkeypatch.setenv("GOOGLE_CLIENT_ID", CLIENT); monkeypatch.delenv("DATABASE_URL")          # no database: no accounts, whatever else is set
    assert c.get("/healthz").get_json()["accounts"] == {"google": False, "email": False}
    # a page on the Pages site may send the session header across to the server
    assert "X-Account" in c.options("/api/account/me", headers={"Origin": A.ORIGIN}).headers["Access-Control-Allow-Headers"]


def test_google_sign_in_makes_the_account_once_and_opens_a_session(c):
    h, r = google(c, "Dana@Example.com", kind="pro")
    d = r.get_json()
    assert r.status_code == 201 and d["new"] is True and d["user"]["email"] == "dana@example.com" and d["user"]["name"] == "Dana" and d["user"]["kind"] == "pro" and d["projects"] == []
    assert len(d["session"]) >= 40 and c.get("/api/account/me", headers=h).get_json()["user"]["email"] == "dana@example.com"
    h2, r2 = google(c, "dana@example.com", kind="home")                                         # the same person again: the same account, its kind kept, a second session
    assert r2.status_code == 200 and r2.get_json()["new"] is False and r2.get_json()["user"]["kind"] == "pro" and h2 != h
    with M.engine().connect() as conn:
        assert conn.execute(sa.select(sa.func.count()).select_from(AC.users)).scalar() == 1 and conn.execute(sa.select(sa.func.count()).select_from(AC.sessions)).scalar() == 2
        stored = [row.token_hash for row in conn.execute(sa.select(AC.sessions))]
    assert h["X-Account"] not in stored and AC.sha(h["X-Account"]) in stored                    # only a hash of the token is kept
    assert c.post("/api/account/google", json={"credential": "x@example.com", "kind": "boss"}).status_code == 422


@pytest.mark.parametrize("change", [{"aud": "someone-else.apps.googleusercontent.com"}, {"iss": "https://evil.example"}, {"exp": "100"}, {"email_verified": "false"}, {"sub": ""}, {"email": "not-an-email"}])
def test_a_google_note_that_is_not_for_us_or_not_good_is_refused(c, monkeypatch, change):
    good = AC.google_claims("eve@example.com")
    monkeypatch.setattr(AC, "google_claims", lambda cred: {**good, **change})
    r = c.post("/api/account/google", json={"credential": "anything"})
    assert r.status_code in (401, 422) and "session" not in r.get_json()
    with M.engine().connect() as conn:
        assert conn.execute(sa.select(sa.func.count()).select_from(AC.users)).scalar() == 0


def test_a_request_without_a_good_session_is_refused(c):
    h, _ = google(c, "dana@example.com")
    for headers in ({}, {"X-Account": "nope"}, {"X-Account": "x" * 300}, {"Authorization": "Bearer " + h["X-Account"]}):
        assert c.get("/api/account/me", headers=headers).status_code == 401
        assert c.post("/api/account/projects", json={"name": "Home"}, headers=headers).status_code == 401
    with M.engine().begin() as conn:                                                           # a session that has run out
        conn.execute(AC.sessions.update().values(expires_at=M.now() - datetime.timedelta(minutes=1)))
    assert c.get("/api/account/me", headers=h).status_code == 401
    h, _ = google(c, "dana@example.com")
    assert c.post("/api/account/signout", headers=h).get_json() == {"signed_out": True} and c.get("/api/account/me", headers=h).status_code == 401


def test_sign_in_by_emailed_code(c):
    assert c.post("/api/account/code", json={"email": "nope"}).status_code == 422 and c.post("/api/account/code", json={}).status_code == 422
    r = c.post("/api/account/code", json={"email": "Fay@Example.com"})
    assert r.get_json() == {"sent": True, "minutes": 10} and len(c.sent) == 1
    to, subject, body = c.sent[0]
    code = code_of(c)
    assert to == "fay@example.com" and len(code) == 6 and code.isdigit() and code in body and "10 minutes" in body
    with M.engine().connect() as conn:
        assert code not in str(conn.execute(sa.select(AC.codes)).first())                       # the code itself is not kept, only a hash
    wrong = "%06d" % ((int(code) + 1) % 1000000)
    assert c.post("/api/account/code/check", json={"email": "fay@example.com", "code": wrong}).status_code == 401
    assert c.post("/api/account/code/check", json={"email": "other@example.com", "code": code}).status_code == 401      # a code is for one address
    assert c.post("/api/account/code/check", json={"email": "fay@example.com", "code": "12"}).status_code == 422
    r = c.post("/api/account/code/check", json={"email": "fay@example.com", "code": code[:3] + " " + code[3:], "kind": "home", "name": "Fay"})
    d = r.get_json()
    assert r.status_code == 201 and d["new"] is True and d["user"] == {"email": "fay@example.com", "name": "Fay", "kind": "home", "since": d["user"]["since"], "rates": None, "business": None}
    assert c.get("/api/account/me", headers={"X-Account": d["session"]}).status_code == 200
    assert c.post("/api/account/code/check", json={"email": "fay@example.com", "code": code}).status_code == 401       # a code works once
    # Google later, same address: the same account
    _, r = google(c, "fay@example.com")
    assert r.get_json()["new"] is False and r.get_json()["user"]["name"] == "Fay"


def test_codes_run_out_cannot_be_guessed_and_cannot_be_flooded(c):
    c.post("/api/account/code", json={"email": "a@example.com"}); code = code_of(c)
    for n in range(AC.CODE_TRIES):
        r = c.post("/api/account/code/check", json={"email": "a@example.com", "code": "%06d" % ((int(code) + 1 + n) % 1000000)})
        assert r.status_code == 401
    assert "Too many wrong tries" in r.get_json()["error"]
    assert c.post("/api/account/code/check", json={"email": "a@example.com", "code": code}).status_code == 401         # the right one no longer works either
    c.post("/api/account/code", json={"email": "b@example.com"}); code = code_of(c)
    with M.engine().begin() as conn:
        conn.execute(AC.codes.update().where(AC.codes.c.email == "b@example.com").values(expires_at=M.now() - datetime.timedelta(seconds=1)))
    assert c.post("/api/account/code/check", json={"email": "b@example.com", "code": code}).status_code == 401
    AC._asks.clear(); n = len(c.sent)
    for _ in range(AC.CODES_PER_EMAIL):
        assert c.post("/api/account/code", json={"email": "c@example.com"}).status_code == 200
    assert c.post("/api/account/code", json={"email": "c@example.com"}).status_code == 429 and len(c.sent) == n + AC.CODES_PER_EMAIL
    AC._asks.clear()
    for _ in range(20):
        c.post("/api/account/code/check", json={"email": "d@example.com", "code": "000000"})
    assert c.post("/api/account/code/check", json={"email": "d@example.com", "code": "000000"}).status_code == 429     # one address, too many tries in ten minutes


def test_projects_are_kept_changed_and_deleted_and_only_by_their_owner(c):
    dana, _ = google(c, "dana@example.com"); eve, _ = google(c, "eve@example.com")
    assert c.post("/api/account/projects", json={"name": "  "}, headers=dana).status_code == 422
    r = c.post("/api/account/projects", json={"name": "Maple Street house", "thumb": picture(), "summary": {"colors": "Sage walls", "floor": "Natural oak hardwood", "range": [2095, 3520], "rooms": 1, "trade": "general",
                                                                                                           "extra": "dropped", "note": {"not": "text"}}}, headers=dana)
    p = r.get_json()["project"]
    assert r.status_code == 201 and p["name"] == "Maple Street house" and p["summary"] == {"colors": "Sage walls", "floor": "Natural oak hardwood", "range": [2095, 3520], "rooms": 1, "trade": "general"}
    im = Image.open(io.BytesIO(base64.b64decode(p["thumb"].split(",", 1)[1])))
    assert im.format == "JPEG" and im.size == (480, 360)                                        # the picture is made small and saved again
    assert c.post("/api/account/projects", json={"name": "Bad", "thumb": "data:image/jpeg;base64,AAAA"}, headers=dana).status_code == 422
    assert c.post("/api/account/projects", json={"name": "Bad", "thumb": "https://example.com/x.jpg"}, headers=dana).status_code == 422
    second = c.post("/api/account/projects", json={"name": "Shore condo"}, headers=dana).get_json()["project"]
    assert second["thumb"] == "" and second["summary"] == {"rooms": 1} and second["room"] is False
    assert [(r["name"], r["whole"], r["summary"]) for r in second["rooms"]] == [("Room 1", False, {})] and p["rooms"][0]["summary"]["colors"] == "Sage walls"      # a project starts with one room
    assert [q["name"] for q in c.get("/api/account/me", headers=dana).get_json()["projects"]] == ["Shore condo", "Maple Street house"]      # the newest first
    assert c.get("/api/account/me", headers=eve).get_json()["projects"] == []
    for path, body in (("/api/account/projects/%d" % p["id"], {"name": "Mine now"}), ("/api/account/projects/%d/delete" % p["id"], {})):
        assert c.post(path, json=body, headers=eve).status_code == 404                           # someone else's project is "not found", the same as none
    r = c.post("/api/account/projects/%d" % p["id"], json={"name": "Maple Street", "summary": {"colors": "Navy walls"}}, headers=dana).get_json()["project"]
    assert r["name"] == "Maple Street" and r["summary"] == {"colors": "Navy walls", "rooms": 1} and r["thumb"] == p["thumb"] and r["rooms"][0]["summary"] == {"colors": "Navy walls"}
    assert [q["name"] for q in c.get("/api/account/me", headers=dana).get_json()["projects"]][0] == "Maple Street"                           # a change brings it to the top
    assert c.post("/api/account/projects/%d/delete" % second["id"], headers=dana).get_json() == {"deleted": True}
    assert c.post("/api/account/projects/%d/delete" % second["id"], headers=dana).status_code == 404
    assert len(c.get("/api/account/me", headers=dana).get_json()["projects"]) == 1


def test_the_name_and_kind_can_be_changed_and_the_account_deleted_with_all_it_kept(c):
    dana, _ = google(c, "dana@example.com"); eve, _ = google(c, "eve@example.com")
    assert c.post("/api/account/me", json={"name": "  Dana   R. ", "kind": "pro"}, headers=dana).get_json()["user"] == {"email": "dana@example.com", "name": "Dana R.", "kind": "pro", "since": c.get("/api/account/me", headers=dana).get_json()["user"]["since"], "rates": None, "business": None}
    assert c.post("/api/account/me", json={"kind": "owner"}, headers=dana).status_code == 422
    c.post("/api/account/projects", json={"name": "Home"}, headers=dana); c.post("/api/account/projects", json={"name": "Eve's place"}, headers=eve)
    assert c.post("/api/account/delete", json={}, headers=dana).status_code == 422 and c.post("/api/account/delete", json={"confirm": "eve@example.com"}, headers=dana).status_code == 422
    assert c.post("/api/account/delete", json={"confirm": "Dana@example.com"}, headers=dana).get_json() == {"deleted": True}
    assert c.get("/api/account/me", headers=dana).status_code == 401
    with M.engine().connect() as conn:
        assert [u.email for u in conn.execute(sa.select(AC.users))] == ["eve@example.com"] and [p.name for p in conn.execute(sa.select(AC.projects))] == ["Eve's place"]
        assert conn.execute(sa.select(sa.func.count()).select_from(AC.sessions)).scalar() == 1
    _, r = google(c, "dana@example.com")                                                        # signing in again starts a new, empty account
    assert r.status_code == 201 and r.get_json()["projects"] == []


def test_the_accounts_tables_join_a_database_that_was_made_before_them(tmp_path, monkeypatch):
    url = "sqlite:///" + str(tmp_path / "old.db")
    old = sa.create_engine(url)
    M.painters.create(old); M.jobs.create(old); M.photos.create(old); M.picks.create(old); M.samples.create(old)
    assert "users" not in sa.inspect(old).get_table_names()
    monkeypatch.setenv("DATABASE_URL", url); M._engine = None
    try:
        assert {"users", "sessions", "login_codes", "projects", "project_parts", "rooms", "room_parts", "painters", "jobs"} <= set(sa.inspect(M.engine()).get_table_names())
    finally:
        M._engine = None


def test_a_google_note_is_checked_with_googles_own_library_for_this_app(monkeypatch):
    from google.auth import exceptions as g_errors
    from google.oauth2 import id_token
    monkeypatch.setenv("GOOGLE_CLIENT_ID", CLIENT); seen = []
    monkeypatch.setattr(id_token, "verify_oauth2_token", lambda cred, req, aud, clock_skew_in_seconds=0: seen.append((cred, aud)) or {"aud": aud, "email": "a@example.com"})
    assert AC.google_claims("the-note") == {"aud": CLIENT, "email": "a@example.com"} and seen == [("the-note", CLIENT)]      # the signature, who it is for and its date are the library's to check
    def bad(*a, **kw): raise ValueError("Token used too late")
    def down(*a, **kw): raise g_errors.TransportError("no route")
    monkeypatch.setattr(id_token, "verify_oauth2_token", bad)
    with pytest.raises(M.Refused) as e: AC.google_claims("x")
    assert e.value.code == 401
    monkeypatch.setattr(id_token, "verify_oauth2_token", down)
    with pytest.raises(M.Refused) as e: AC.google_claims("x")
    assert e.value.code == 503


def test_an_email_goes_through_the_email_service_or_is_refused(monkeypatch):
    class Reply:
        def __init__(self, code): self.status_code = code
    posted = []
    monkeypatch.setattr(AC.requests, "post", lambda url, **kw: posted.append((url, kw)) or Reply(200))
    monkeypatch.delenv("EMAIL_KEY", raising=False); monkeypatch.delenv("EMAIL_FROM", raising=False)
    with A.app.app_context():
        with pytest.raises(M.Refused) as e: AC.send_email("a@example.com", "Hi", "Body")
        assert e.value.code == 503 and posted == []
        monkeypatch.setenv("EMAIL_KEY", "re_key"); monkeypatch.setenv("EMAIL_FROM", "HueQuote <hello@example.com>")
        AC.send_email("a@example.com", "Hi", "Body")
        url, kw = posted[0]
        assert url == "https://api.resend.com/emails" and kw["headers"] == {"Authorization": "Bearer re_key"} and kw["json"] == {"from": "HueQuote <hello@example.com>", "to": ["a@example.com"], "subject": "Hi", "text": "Body"}
        monkeypatch.setattr(AC.requests, "post", lambda url, **kw: Reply(403))
        with pytest.raises(M.Refused) as e: AC.send_email("a@example.com", "Hi", "Body")
        assert e.value.code == 503


def test_a_saved_room_is_kept_in_parts_and_given_back_only_to_its_owner(c, monkeypatch):
    dana, _ = google(c, "dana@example.com"); eve, _ = google(c, "eve@example.com")
    made = c.post("/api/account/projects", json={"name": "Maple Street"}, headers=dana).get_json()["project"]
    pid, rid = made["id"], made["rooms"][0]["id"]
    path = "/api/account/rooms/%d/parts/" % rid
    photo = {"seg": {"photo": picture((640, 480)), "objects": [{"id": 1, "kind": "furniture"}], "mask_format": 2}}
    assert c.post(path + "p0", json=photo, headers=dana).get_json()["saved"] is True
    assert c.post(path + "empty", json={"photo": picture((640, 480))}, headers=dana).status_code == 200 and c.post(path + "pold", json={"seg": {"photo": "x"}}, headers=dana).status_code == 200
    assert c.get("/api/account/me", headers=dana).get_json()["projects"][0]["room"] is False               # not a whole room until its index is there
    index = {"v": 1, "versions": [{"part": "p0", "first": True}], "state": {"paint": {"walls": "#B9C4A7"}, "floorKey": "natural"}, "scan": None, "parts": ["p0", "empty"]}
    assert c.post(path + "index", json=index, headers=dana).status_code == 200
    assert c.get("/api/account/me", headers=dana).get_json()["projects"][0]["room"] is True and c.get("/api/account/me", headers=dana).get_json()["projects"][0]["rooms"][0]["whole"] is True
    assert c.get(path + "index", headers=dana).get_json() == index and c.get(path + "p0", headers=dana).get_json() == photo      # given back exactly as sent
    assert c.get(path + "pold", headers=dana).status_code == 404                                           # the index named the parts of the room: the rest were let go
    with M.engine().connect() as conn:
        rows = {r.name: r for r in conn.execute(sa.select(AC.room_parts))}
    assert set(rows) == {"p0", "empty", "index"} and rows["p0"].data[:2] == b"\x1f\x8b" and rows["p0"].size == len(rows["p0"].data)      # kept squeezed
    # a part is replaced by saving it again; names are plain; what is sent must be an object
    assert c.post(path + "p0", json={"seg": {"photo": "again"}}, headers=dana).status_code == 200 and c.get(path + "p0", headers=dana).get_json() == {"seg": {"photo": "again"}}
    for bad in ("P0", "p-0", "x" * 25, "..%2Findex"):
        assert c.post(path + bad, json={"a": 1}, headers=dana).status_code in (404, 422), bad
    assert c.post(path + "p1", json=[1, 2], headers=dana).status_code == 422 and c.post(path + "p1", json={}, headers=dana).status_code == 422
    # someone else, or no one: nothing is given or taken
    for h in (eve, {}):
        assert c.get(path + "index", headers=h).status_code in (401, 404) and c.post(path + "p0", json={"a": 1}, headers=h).status_code in (401, 404)
    assert c.get(path + "p0", headers=dana).get_json() == {"seg": {"photo": "again"}}
    # limits: so many parts to a room, so much kept for an account
    for n in range(AC.MAX_PARTS - 3):
        assert c.post(path + "q%d" % n, json={"a": n}, headers=dana).status_code == 200
    r = c.post(path + "onemore", json={"a": 1}, headers=dana)
    assert r.status_code == 422 and "as many pictures" in r.get_json()["error"] and c.post(path + "q0", json={"a": "replaced"}, headers=dana).status_code == 200
    monkeypatch.setattr(AC, "MAX_KEPT", sum(r.size for r in rows.values()))
    r = c.post(path + "q1", json={"big": "y" * 4000 + os.urandom(3000).hex()}, headers=dana)
    assert r.status_code == 422 and "saved rooms are full" in r.get_json()["error"]
    # deleting the project, or the account, takes the parts with it
    other = c.post("/api/account/projects", json={"name": "Shore condo"}, headers=dana).get_json()["project"]["rooms"][0]["id"]
    monkeypatch.setattr(AC, "MAX_KEPT", 150 * 1024 * 1024)
    assert c.post("/api/account/rooms/%d/parts/index" % other, json={"v": 1}, headers=dana).status_code == 200
    assert c.post("/api/account/projects/%d/delete" % pid, headers=dana).get_json() == {"deleted": True} and c.get(path + "index", headers=dana).status_code == 404
    with M.engine().connect() as conn:
        assert [r.room_id for r in conn.execute(sa.select(AC.room_parts))] == [other] and [r.id for r in conn.execute(sa.select(AC.rooms))] == [other]
    assert c.post("/api/account/delete", json={"confirm": "dana@example.com"}, headers=dana).get_json() == {"deleted": True}
    with M.engine().connect() as conn:
        assert [conn.execute(sa.select(sa.func.count()).select_from(t)).scalar() for t in (AC.room_parts, AC.rooms, AC.parts, AC.projects)] == [0, 0, 0, 0]


def test_a_project_holds_up_to_ten_rooms_each_kept_on_its_own(c, monkeypatch):
    dana, _ = google(c, "dana@example.com"); eve, _ = google(c, "eve@example.com")
    p = c.post("/api/account/projects", json={"name": "Maple Street", "room": "  Living   room ", "thumb": picture(), "summary": {"colors": "Sage walls"}}, headers=dana).get_json()["project"]
    pid, living = p["id"], p["rooms"][0]["id"]
    assert [r["name"] for r in p["rooms"]] == ["Living room"] and p["summary"] == {"colors": "Sage walls", "rooms": 1}
    # one more room goes after the ones that are there; with no name it is numbered
    r = c.post("/api/account/projects/%d/rooms" % pid, json={"name": "Bedroom", "summary": {"colors": "Navy walls", "range": [900, 1500]}, "thumb": picture((800, 600), "PNG")}, headers=dana)
    bed, q = r.get_json()["room"], r.get_json()["project"]
    assert r.status_code == 201 and [(x["id"], x["name"]) for x in q["rooms"]] == [(living, "Living room"), (bed, "Bedroom")] and q["rooms"][1]["summary"] == {"colors": "Navy walls", "range": [900, 1500]}
    assert q["summary"] == {"colors": "Sage walls", "rooms": 2} and q["thumb"] == p["thumb"]                 # the project's picture and look stay its first room's
    third = c.post("/api/account/projects/%d/rooms" % pid, json={}, headers=dana).get_json()
    assert [x["name"] for x in third["project"]["rooms"]] == ["Living room", "Bedroom", "Room 3"]
    assert c.post("/api/account/projects/%d/rooms" % pid, json={"name": "x" * 61}, headers=dana).status_code == 422
    # each room keeps its own parts under the same names
    for rid, color in ((living, "#B9C4A7"), (bed, "#2F4058")):
        assert c.post("/api/account/rooms/%d/parts/p0" % rid, json={"seg": {"photo": color}}, headers=dana).status_code == 200
        assert c.post("/api/account/rooms/%d/parts/index" % rid, json={"v": 1, "parts": ["p0"], "state": {"paint": {"walls": color}}}, headers=dana).status_code == 200
    assert c.get("/api/account/rooms/%d/parts/index" % living, headers=dana).get_json()["state"] == {"paint": {"walls": "#B9C4A7"}}
    assert c.get("/api/account/rooms/%d/parts/p0" % bed, headers=dana).get_json() == {"seg": {"photo": "#2F4058"}}
    rooms = c.get("/api/account/me", headers=dana).get_json()["projects"][0]["rooms"]
    assert [(x["name"], x["whole"]) for x in rooms] == [("Living room", True), ("Bedroom", True), ("Room 3", False)]
    # a room is renamed, and its look and picture brought up to date; the first room's are the project's
    r = c.post("/api/account/rooms/%d" % bed, json={"name": "Main bedroom"}, headers=dana).get_json()
    assert r["room"] == bed and [x["name"] for x in r["project"]["rooms"]] == ["Living room", "Main bedroom", "Room 3"] and r["project"]["rooms"][1]["summary"] == {"colors": "Navy walls", "range": [900, 1500]}
    assert c.post("/api/account/rooms/%d" % bed, json={"name": " "}, headers=dana).status_code == 422
    r = c.post("/api/account/rooms/%d" % living, json={"summary": {"colors": "Clay walls"}, "thumb": picture((640, 640))}, headers=dana).get_json()["project"]
    assert r["summary"] == {"colors": "Clay walls", "rooms": 3} and r["thumb"] != p["thumb"] and r["name"] == "Maple Street"
    # someone else, or no one, finds nothing there
    for h in (eve, {}):
        for path, body in (("/api/account/projects/%d/rooms" % pid, {"name": "Den"}), ("/api/account/rooms/%d" % bed, {"name": "Mine"}), ("/api/account/rooms/%d/delete" % bed, {}), ("/api/account/rooms/%d/parts/p0" % bed, {"a": 1})):
            assert c.post(path, json=body, headers=h).status_code in (401, 404), path
        assert c.get("/api/account/rooms/%d/parts/index" % bed, headers=h).status_code in (401, 404)
    # a room is taken out with its parts; the first room going makes the next one the project's picture; the last room stays
    r = c.post("/api/account/rooms/%d/delete" % living, headers=dana).get_json()
    assert r["deleted"] is True and [x["name"] for x in r["project"]["rooms"]] == ["Main bedroom", "Room 3"] and r["project"]["summary"] == {"colors": "Navy walls", "range": [900, 1500], "rooms": 2}
    assert c.get("/api/account/rooms/%d/parts/index" % living, headers=dana).status_code == 404 and c.get("/api/account/rooms/%d/parts/index" % bed, headers=dana).status_code == 200
    with M.engine().connect() as conn:
        assert {row.room_id for row in conn.execute(sa.select(AC.room_parts))} == {bed}
    assert c.post("/api/account/rooms/%d/delete" % third["room"], headers=dana).status_code == 200
    r = c.post("/api/account/rooms/%d/delete" % bed, headers=dana)
    assert r.status_code == 422 and "only room" in r.get_json()["error"]
    # a room added after one was removed still goes last, and ten is the most
    names = [c.post("/api/account/projects/%d/rooms" % pid, json={"name": "Room %s" % ch}, headers=dana).status_code for ch in "abcdefghi"]
    assert names == [201] * 9 and [x["name"] for x in c.get("/api/account/me", headers=dana).get_json()["projects"][0]["rooms"]] == ["Main bedroom"] + ["Room %s" % ch for ch in "abcdefghi"]
    r = c.post("/api/account/projects/%d/rooms" % pid, json={"name": "One too many"}, headers=dana)
    assert r.status_code == 422 and "up to 10 rooms" in r.get_json()["error"]
    # what an account may keep is counted over all its rooms together
    with M.engine().connect() as conn:
        kept = conn.execute(sa.select(sa.func.sum(AC.room_parts.c.size))).scalar()
    monkeypatch.setattr(AC, "MAX_KEPT", kept + 100)
    other = c.get("/api/account/me", headers=dana).get_json()["projects"][0]["rooms"][1]["id"]
    r = c.post("/api/account/rooms/%d/parts/p0" % other, json={"big": os.urandom(3000).hex()}, headers=dana)
    assert r.status_code == 422 and "saved rooms are full" in r.get_json()["error"]


def test_a_project_saved_before_rooms_is_given_its_room_and_keeps_everything(c):
    dana, _ = google(c, "dana@example.com"); eve, _ = google(c, "eve@example.com")
    t = M.now() - datetime.timedelta(days=2)
    index = {"v": 1, "versions": [{"part": "p0", "first": True}], "parts": ["p0", "empty"], "state": {"paint": {"walls": "#B9C4A7"}}}
    with M.engine().begin() as conn:      # as V45 left it: the project holds the room's parts itself, and there are no rooms
        uid = {u.email: u.id for u in conn.execute(sa.select(AC.users))}
        thumb = AC.clean_thumb(picture())
        old = conn.execute(AC.projects.insert().values(user_id=uid["dana@example.com"], name="My room, Dec 26", created_at=t, updated_at=t, summary={"colors": "Sage walls", "rooms": 1}, thumb=thumb)).inserted_primary_key[0]
        bare = conn.execute(AC.projects.insert().values(user_id=uid["dana@example.com"], name="Picture only", created_at=t, updated_at=t - datetime.timedelta(hours=1), summary={}, thumb=None)).inserted_primary_key[0]
        hers = conn.execute(AC.projects.insert().values(user_id=uid["eve@example.com"], name="Eve's", created_at=t, updated_at=t, summary={}, thumb=None)).inserted_primary_key[0]
        for name, body in (("index", index), ("p0", {"seg": {"photo": "the photo"}}), ("empty", {"photo": "bare"})):
            data = AC.gzip.compress(AC.json.dumps(body).encode())
            conn.execute(AC.parts.insert().values(project_id=old, name=name, data=data, size=len(data), updated_at=t))
    ps = c.get("/api/account/me", headers=dana).get_json()["projects"]
    assert [(p["name"], p["room"], [(r["name"], r["whole"]) for r in p["rooms"]]) for p in ps] == [("My room, Dec 26", True, [("Room 1", True)]), ("Picture only", False, [("Room 1", False)])]
    assert ps[0]["summary"] == {"colors": "Sage walls", "rooms": 1} and ps[0]["rooms"][0]["summary"] == {"colors": "Sage walls", "rooms": 1} and ps[0]["thumb"].startswith("data:image/jpeg") and ps[0]["updated"] == M.stamp(t)
    rid = ps[0]["rooms"][0]["id"]
    assert c.get("/api/account/rooms/%d/parts/index" % rid, headers=dana).get_json() == index and c.get("/api/account/rooms/%d/parts/p0" % rid, headers=dana).get_json() == {"seg": {"photo": "the photo"}}
    with M.engine().connect() as conn:      # moved, not copied; someone else's project waits for its own owner
        assert [r.project_id for r in conn.execute(sa.select(AC.parts))] == [] and sorted(r.name for r in conn.execute(sa.select(AC.room_parts))) == ["empty", "index", "p0"]
        assert [r.project_id for r in conn.execute(sa.select(AC.rooms).order_by(AC.rooms.c.id))] == [old, bare]
    assert c.get("/api/account/me", headers=dana).get_json()["projects"] == ps                    # coming back again changes nothing
    with M.engine().connect() as conn:
        assert conn.execute(sa.select(sa.func.count()).select_from(AC.rooms)).scalar() == 2
    assert [len(p["rooms"]) for p in c.get("/api/account/me", headers=eve).get_json()["projects"]] == [1]
    # it also happens when the first thing asked for is the room itself, by its old address
    with M.engine().begin() as conn:
        late = conn.execute(AC.projects.insert().values(user_id=uid["dana@example.com"], name="Older still", created_at=t, updated_at=t, summary={}, thumb=None)).inserted_primary_key[0]
        data = AC.gzip.compress(b'{"v":1}')
        conn.execute(AC.parts.insert().values(project_id=late, name="index", data=data, size=len(data), updated_at=t))
    assert c.get("/api/account/projects/%d/parts/index" % late, headers=dana).get_json() == {"v": 1}


def test_a_page_from_before_rooms_still_saves_and_opens_its_room(c):
    """The page and the server go live a few minutes apart, and a browser may hold the older page for a while: the
    addresses that page uses for a project's parts mean the project's first room."""
    dana, _ = google(c, "dana@example.com")
    p = c.post("/api/account/projects", json={"name": "My room, Dec 27", "thumb": picture(), "summary": {"rooms": 1, "colors": "Sage walls"}}, headers=dana).get_json()["project"]
    old = "/api/account/projects/%d/parts/" % p["id"]
    assert c.post(old + "p0", json={"seg": {"photo": "x"}}, headers=dana).get_json()["saved"] is True and c.post(old + "index", json={"v": 1, "parts": ["p0"]}, headers=dana).status_code == 200
    q = c.get("/api/account/me", headers=dana).get_json()["projects"][0]
    assert q["room"] is True and q["rooms"][0]["whole"] is True
    assert c.get(old + "index", headers=dana).get_json() == c.get("/api/account/rooms/%d/parts/index" % q["rooms"][0]["id"], headers=dana).get_json() == {"v": 1, "parts": ["p0"]}
    c.post("/api/account/projects/%d/rooms" % p["id"], json={"name": "Bedroom"}, headers=dana)
    assert c.get(old + "p0", headers=dana).get_json() == {"seg": {"photo": "x"}}                     # still the first room, with a second one there
    r = c.post("/api/account/projects/%d" % p["id"], json={"summary": {"rooms": 1, "colors": "Navy walls"}, "thumb": picture((640, 640))}, headers=dana).get_json()["project"]
    assert r["rooms"][0]["summary"]["colors"] == "Navy walls" and r["summary"] == {"colors": "Navy walls", "rooms": 2} and r["thumb"] != p["thumb"]


def test_what_was_answered_for_the_whole_job_is_kept_with_the_project(c):
    """Who buys the paint, and the stairs (with the room they are counted in), are asked once for a project (V48)."""
    dana, _ = google(c, "dana@example.com"); eve, _ = google(c, "eve@example.com")
    assert c.post("/api/account/projects", json={"name": "No answers yet"}, headers=dana).get_json()["project"]["job"] == {}
    sent = {"supply": "me", "stairs": "1", "stairsRoom": 7, "bad key!": "x", "long": "y" * 41, "flag": True, "deep": {"a": 1}, "none": None, "blank": "  ", "neg": -1}
    p = c.post("/api/account/projects", json={"name": "Maple Street", "room": "Living room", "job": sent}, headers=dana).get_json()["project"]
    pid = p["id"]
    assert p["job"] == {"supply": "me", "stairs": "1", "stairsRoom": 7}                             # short words and whole numbers under short names; the rest is dropped
    assert c.get("/api/account/me", headers=dana).get_json()["projects"][0]["job"] == p["job"]
    # it is kept as a whole, as the page sends it; a rename leaves it alone; nobody else can touch it
    r = c.post("/api/account/projects/%d" % pid, json={"job": {"supply": "pro"}}, headers=dana).get_json()["project"]
    assert r["job"] == {"supply": "pro"} and r["name"] == "Maple Street"
    assert c.post("/api/account/projects/%d" % pid, json={"name": "Maple St"}, headers=dana).get_json()["project"]["job"] == {"supply": "pro"}
    assert c.post("/api/account/projects/%d" % pid, json={"job": {"supply": "me"}}, headers=eve).status_code == 404
    assert c.post("/api/account/projects/%d" % pid, json={"job": "pro"}, headers=dana).get_json()["project"]["job"] == {}
    # the stairs are counted with one room. When that room is taken out they are asked about again; another room going changes nothing.
    bed = c.post("/api/account/projects/%d/rooms" % pid, json={"name": "Bedroom"}, headers=dana).get_json()["room"]
    den = c.post("/api/account/projects/%d/rooms" % pid, json={"name": "Den"}, headers=dana).get_json()["room"]
    job = {"supply": "pro", "stairs": "2", "stairsRoom": bed}
    assert c.post("/api/account/projects/%d" % pid, json={"job": job}, headers=dana).get_json()["project"]["job"] == job
    assert c.post("/api/account/rooms/%d/delete" % den, headers=dana).get_json()["project"]["job"] == job
    assert c.post("/api/account/rooms/%d/delete" % bed, headers=dana).get_json()["project"]["job"] == {"supply": "pro"}
    assert c.post("/api/account/rooms/%d" % p["rooms"][0]["id"], json={"name": "Front room"}, headers=dana).get_json()["project"]["job"] == {"supply": "pro"}      # saving a room leaves it alone too


def test_a_database_from_before_job_answers_gains_the_column_and_loses_nothing(tmp_path, monkeypatch):
    url = "sqlite:///" + str(tmp_path / "v47.db")
    monkeypatch.setenv("DATABASE_URL", url); monkeypatch.setenv("GOOGLE_CLIENT_ID", CLIENT); M._engine = None
    monkeypatch.setattr(AC, "google_claims", lambda cred: {"aud": CLIENT, "iss": "https://accounts.google.com", "exp": str(int(time.time()) + 600), "email": cred, "email_verified": "true", "sub": "g-" + cred})
    try:
        c = A.app.test_client()
        dana = {"X-Account": c.post("/api/account/google", json={"credential": "dana@example.com"}).get_json()["session"]}
        pid = c.post("/api/account/projects", json={"name": "Saved in V47", "thumb": picture(), "summary": {"colors": "Sage walls"}}, headers=dana).get_json()["project"]["id"]
        with M.engine().begin() as conn:                                  # as V47 left the table: no column for the job's answers
            conn.execute(sa.text("ALTER TABLE projects DROP COLUMN job"))
        assert "job" not in {col["name"] for col in sa.inspect(M.engine()).get_columns("projects")}
        M._engine = None                                                  # the server starts again, on V48
        assert "job" in {col["name"] for col in sa.inspect(M.engine()).get_columns("projects")}
        p = c.get("/api/account/me", headers=dana).get_json()["projects"][0]
        assert (p["id"], p["name"], p["job"], p["summary"], [r["name"] for r in p["rooms"]]) == (pid, "Saved in V47", {}, {"colors": "Sage walls", "rooms": 1}, ["Room 1"]) and p["thumb"].startswith("data:image/jpeg")
        assert c.post("/api/account/projects/%d" % pid, json={"job": {"supply": "me"}}, headers=dana).get_json()["project"]["job"] == {"supply": "me"}
    finally:
        M._engine = None
