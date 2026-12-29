"""Checks for replies inside the project in My projects (V52): the account's list carries each request it sent that
is still open or has a pro chosen, with the replies so far; and a one-room request sent while signed in is tied to
the account. On a throwaway database, with Google sign-in stood in for."""
import datetime, json, secrets
import sqlalchemy as sa
from test_project_request import c, sign_in, contractor, project, send, jpeg, PAINT, FLOOR, CODE, OWNER      # noqa: F401 (c is the fixture)
from ai_beta import match as M


def mine(c, who):
    r = c.get("/api/account/me", headers=who)
    assert r.status_code == 200, r.get_json()
    return r.get_json()["requests"]


def links(c):
    """The private link of each pro on the newest job, in the order picked."""
    return [k["token"] for k in c.get("/api/match/admin/jobs", headers=OWNER).get_json()["jobs"][0]["picks"]]


def one_room(c, pro):
    """A request for one room, sent the way a page sends it: the access code, and no account."""
    r = c.post("/api/match/jobs", json={"zip": "08520", "trade": "general", "first_name": "Dana", "town": "East Windsor", "phone": "(609) 555-0142", "email": "dana@example.com", "agree": True,
                                        "painters": [pro], "photos": [{"painted": jpeg(), "before": jpeg((200, 196, 185))}], "job": PAINT}, headers=CODE)
    assert r.status_code == 201, r.get_json()
    return r.get_json()["token"]


def test_a_projects_request_is_in_the_account_with_each_reply_as_it_comes(c):
    dana, eve = sign_in(c, "dana@example.com"), sign_in(c, "eve@example.com")
    pros = [contractor(c, "Cedar Lane Builders"), contractor(c, "Hightstown Renovations")]
    pid, (kitchen, den) = project(c, dana)
    assert mine(c, dana) == []
    token = send(c, dana, pid, [{"id": kitchen, "job": PAINT}, {"id": den, "job": FLOOR}], painters=pros).get_json()["token"]
    # sent: the project it came from, the rooms that went, who it went to, and nothing answered yet
    (r,) = mine(c, dana)
    assert r["token"] == token and r["project"] == pid and r["state"] == "open" and r["trade"] == "general" and r["rooms"] == ["Kitchen", "Den"] and r["estimate"] == {"price": 3385, "range": [2915, 3865]}
    assert [(k["business"], k["google"], k["verified"], k["answer"], k["price"], k["chosen"]) for k in r["picks"]] == [("Cedar Lane Builders", False, True, None, None, False), ("Hightstown Renovations", False, True, None, None, False)]
    assert r["sent"].endswith("Z") and r["expires"] > r["sent"]
    # the replies, as they come
    first, second = links(c)
    assert c.post("/api/match/pick/%s/reply" % first, json={"answer": "counter", "price": 3600, "note": "Both rooms in one week."}).status_code == 200
    (r,) = mine(c, dana)
    assert [(k["answer"], k["price"], k["note"]) for k in r["picks"]] == [("counter", 3600, "Both rooms in one week."), (None, None, "")] and r["picks"][0]["replied"]
    assert c.post("/api/match/pick/%s/reply" % second, json={"answer": "visit"}).status_code == 200
    assert [k["answer"] for k in mine(c, dana)[0]["picks"]] == ["counter", "visit"]
    # no phone, email or street address is in it: the customer's or a pro's
    text = json.dumps(mine(c, dana))
    assert "555" not in text and "@" not in text and "phone" not in text and "email" not in text, text
    # signing in gives the same list; another account has none of it
    again = c.post("/api/account/google", json={"credential": "dana@example.com"}).get_json()
    assert [x["token"] for x in again["requests"]] == [token] and mine(c, eve) == []
    # one is chosen: the request is still listed, and says which
    pick = c.get("/api/match/jobs/" + token).get_json()["picks"][0]["id"]
    assert c.post("/api/match/jobs/%s/choose" % token, json={"pick": pick}).status_code == 200
    (r,) = mine(c, dana)
    assert r["state"] == "matched" and [k["chosen"] for k in r["picks"]] == [True, False]
    assert "555" not in json.dumps(r) and "@" not in json.dumps(r)                       # the contact details are on the request's own page, not here


def test_a_pro_from_googles_list_has_no_name_in_the_account(c):
    dana = sign_in(c, "dana@example.com")
    pro = contractor(c, "Cedar Lane Builders")
    pid, (kitchen, den) = project(c, dana)
    token = send(c, dana, pid, [{"id": kitchen, "job": PAINT}], painters=[pro]).get_json()["token"]
    with M.engine().begin() as conn:      # a second pick, from Google's list: only the place ID is kept with it
        job = conn.execute(sa.select(M.jobs.c.id)).scalar()
        conn.execute(M.picks.insert().values(job_id=job, place_id="place-brightside-01", token=secrets.token_urlsafe(24), created_at=M.now()))
    (r,) = mine(c, dana)
    assert [(k["business"], k["google"], k["verified"]) for k in r["picks"]] == [("Cedar Lane Builders", False, True), (None, True, False)] and "place-" not in json.dumps(r)


def test_a_request_that_was_withdrawn_or_ran_out_is_not_listed(c):
    dana = sign_in(c, "dana@example.com")
    pro = contractor(c, "Cedar Lane Builders")
    pid, (kitchen, den) = project(c, dana)
    gone = send(c, dana, pid, [{"id": kitchen, "job": PAINT}], painters=[pro]).get_json()["token"]
    old = send(c, dana, pid, [{"id": den, "job": FLOOR}], painters=[pro]).get_json()["token"]
    kept = send(c, dana, pid, [{"id": kitchen, "job": PAINT}, {"id": den, "job": FLOOR}], painters=[pro]).get_json()["token"]
    assert [x["token"] for x in mine(c, dana)] == [kept, old, gone]                      # newest first
    assert c.post("/api/match/jobs/%s/cancel" % gone).status_code == 200
    with M.engine().begin() as conn:
        conn.execute(M.jobs.update().where(M.jobs.c.token == old).values(expires_at=M.now() - datetime.timedelta(minutes=1)))
    assert [x["token"] for x in mine(c, dana)] == [kept]
    # the project is deleted: its request stays in the account, in no project
    assert c.post("/api/account/projects/%d/delete" % pid, json={}, headers=dana).status_code == 200
    (r,) = mine(c, dana)
    assert r["token"] == kept and r["project"] is None and r["rooms"] == ["Kitchen", "Den"]


def test_a_one_room_request_sent_while_signed_in_is_tied_to_the_account(c):
    dana, eve = sign_in(c, "dana@example.com"), sign_in(c, "eve@example.com")
    pro = contractor(c, "Cedar Lane Builders")
    pid, (kitchen, den) = project(c, dana)
    theirs = project(c, eve, sendable=("Porch",))[1][0]
    token = one_room(c, pro)
    assert mine(c, dana) == []                                                           # sent with no account: it is in none
    # who may tie it, and to what. A refusal writes nothing.
    assert c.post("/api/account/requests", json={"token": token, "room": kitchen}).status_code == 401
    assert c.post("/api/account/requests", json={"token": "x" * 32, "room": kitchen}, headers=dana).status_code == 404
    assert c.post("/api/account/requests", json={"room": kitchen}, headers=dana).status_code == 404
    assert c.post("/api/account/requests", json={"token": token, "room": theirs}, headers=dana).status_code == 404      # a room of someone else's
    assert mine(c, dana) == [] and mine(c, eve) == []
    # tied, with the room it was sent from: it is in that room's project
    r = c.post("/api/account/requests", json={"token": token, "room": kitchen}, headers=dana)
    assert r.status_code == 200 and r.get_json()["request"]["project"] == pid and r.get_json()["request"]["rooms"] == [], r.get_json()
    (got,) = mine(c, dana)
    assert got["token"] == token and got["project"] == pid and got["rooms"] == [] and got["estimate"]["price"] == 1245 and [k["business"] for k in got["picks"]] == ["Cedar Lane Builders"]
    # asked again, nothing changes; another account cannot take it
    assert c.post("/api/account/requests", json={"token": token}, headers=dana).status_code == 200 and mine(c, dana)[0]["project"] == pid
    r = c.post("/api/account/requests", json={"token": token, "room": theirs}, headers=eve)
    assert r.status_code == 409 and "another account" in r.get_json()["error"] and mine(c, eve) == [] and mine(c, dana)[0]["project"] == pid
    # sent from a room that is in no project: it is in the account, in no project
    loose = one_room(c, pro)
    assert c.post("/api/account/requests", json={"token": loose, "room": "kitchen"}, headers=dana).status_code == 200
    assert [(x["token"], x["project"]) for x in mine(c, dana)] == [(loose, None), (token, pid)]
    # the request itself is what it was: the pro's page and the customer's page read as before
    st = c.get("/api/match/jobs/" + token).get_json()
    assert st["state"] == "open" and st["rooms"] == [] and st["estimate"]["price"] == 1245
