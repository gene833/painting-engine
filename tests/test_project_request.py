"""Checks for one request to pros that covers a whole project (V51): several rooms of a signed-in customer's project go
out as one request. On a throwaway database, with Google sign-in stood in for."""
import base64, io, os, sys, time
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
CODE = {"Authorization": "Bearer " + os.environ["BETA_ACCESS_TOKEN"]}
OWNER = {"Authorization": "Bearer owner-password-123"}
KITCHEN, DEN = (90, 120, 95), (47, 64, 88)        # the color each room's sent picture is, so the right one can be told


def jpeg(color=(120, 140, 110), size=(640, 480)):
    out = io.BytesIO()
    Image.fromarray(np.full(size[::-1] + (3,), color, np.uint8)).save(out, "JPEG", quality=90)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()


def color_of(reply):
    return tuple(int(v) for v in np.asarray(Image.open(io.BytesIO(reply.data)).convert("RGB")).reshape(-1, 3).mean(0).round())


def near(a, b):
    return all(abs(x - y) <= 4 for x, y in zip(a, b))


PAINT = {"dimensions": {"L": 12, "W": 14, "H": 8, "D": 2, "V": 1, "P": 52, "A": 362.5, "C": 168, "T": 46}, "scope": {"walls": True, "ceiling": False, "trim": False, "doors": False, "move": False, "supply": False},
         "sheen": "Eggshell", "price": 1245, "range": [1195, 1290], "lines": [{"label": "Painting", "sub": "Walls, about 363 sq ft", "range": [1195, 1290]}],
         "colors": [{"where": "Walls", "name": "Sage", "hex": "#B7C1A8"}], "size_source": "photos", "wants": [], "preview": "paint"}
FLOOR = {"dimensions": {"L": 11, "W": 13, "H": 8}, "scope": {"move": True}, "sheen": "", "price": 2140, "range": [1720, 2575],
         "lines": [{"label": "New floor: oak hardwood", "sub": "about 143 sq ft, installed", "range": [1430, 2145]}, {"label": "Taking out the old carpet", "sub": "about 143 sq ft, hauled away", "range": [290, 430]}],
         "colors": [], "size_source": "rough", "wants": ["The picture shows the room the way they would like it, which may include things moved, added or taken out"], "preview": "ai"}


@pytest.fixture
def c(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(tmp_path / "project.db"))
    monkeypatch.setenv("ADMIN_PASSWORD", "owner-password-123"); monkeypatch.setenv("BETA_ACCESS_TOKEN", "t" * 32); monkeypatch.setenv("GOOGLE_CLIENT_ID", CLIENT)
    M._engine = None; M._fails.clear(); AC._asks.clear()
    monkeypatch.setattr(AC, "google_claims", lambda cred: {"aud": CLIENT, "iss": "https://accounts.google.com", "exp": str(int(time.time()) + 600), "email": cred, "email_verified": "true", "sub": "g-" + cred})
    yield A.app.test_client()
    M._engine = None


def sign_in(c, email):
    return {"X-Account": c.post("/api/account/google", json={"credential": email}).get_json()["session"], **CODE}


def contractor(c, business, **kw):
    body = {"business": business, "contact": business.split()[0], "phone": "609-555-0110", "email": business.split()[0].lower() + "@example.com", "alerts": "email", "zips": ["08520"],
            "towns": ["East Windsor"], "reg_no": "13VH0000000", "insured": True, "verified": True, "trade": "general", **kw}
    r = c.post("/api/match/admin/painters", json=body, headers=OWNER)
    assert r.status_code == 201, r.get_json()
    return r.get_json()["painter"]["id"]


def project(c, who, sendable=("Kitchen", "Den"), also=()):
    """A project whose rooms are kept. The sendable ones have the two pictures a request goes out with; the others
    were saved before those were kept."""
    names = list(sendable) + list(also)
    p = c.post("/api/account/projects", json={"name": "Maple Street", "room": names[0], "thumb": jpeg()}, headers=who).get_json()["project"]
    ids = [p["rooms"][0]["id"]] + [c.post("/api/account/projects/%d/rooms" % p["id"], json={"name": n}, headers=who).get_json()["room"] for n in names[1:]]
    for rid, name, color in zip(ids, names, (KITCHEN, DEN, (10, 10, 10), (200, 200, 200))):
        keep = ["p0"] + (["look", "before"] if name in sendable else [])
        assert c.post("/api/account/rooms/%d/parts/p0" % rid, json={"seg": {"photo": "x"}}, headers=who).status_code == 200
        if name in sendable:
            assert c.post("/api/account/rooms/%d/parts/look" % rid, json={"img": jpeg(color)}, headers=who).status_code == 200
            assert c.post("/api/account/rooms/%d/parts/before" % rid, json={"img": jpeg((200, 196, 185))}, headers=who).status_code == 200
        assert c.post("/api/account/rooms/%d/parts/index" % rid, json={"v": 1, "parts": keep, "state": {}}, headers=who).status_code == 200
    return p["id"], ids


def send(c, who, pid, rooms, **over):
    body = {"zip": "08520", "trade": "general", "first_name": "Dana", "town": "East Windsor", "phone": "(609) 555-0142", "email": "dana@example.com", "agree": True, "rooms": rooms, **over}
    return c.post("/api/account/projects/%d/request" % pid, json=body, headers=who)


def jobs_kept():
    with M.engine().connect() as conn:
        return conn.execute(sa.select(sa.func.count()).select_from(M.jobs)).scalar(), conn.execute(sa.select(sa.func.count()).select_from(M.photos)).scalar()


def test_one_request_covers_the_rooms_chosen_and_the_pro_sees_each_one(c):
    dana = sign_in(c, "dana@example.com")
    pros = [contractor(c, "Cedar Lane Builders"), contractor(c, "Hightstown Renovations")]
    pid, (kitchen, den) = project(c, dana)
    # the page sends each room's id and job file. A name or a total of its own is not taken: those are the server's.
    r = send(c, dana, pid, [{"id": kitchen, "job": dict(PAINT, name="Not this")}, {"id": den, "job": FLOOR}], painters=pros, price=1, range=[1, 2], project={"name": "Not this either"})
    d = r.get_json()
    assert r.status_code == 201 and d["rooms"] == 2 and d["days"] == 30 and len(d["token"]) >= 30, d
    # the customer's page: the total is the sum, and the rooms are named in the order sent
    st = c.get("/api/match/jobs/" + d["token"]).get_json()
    assert st["state"] == "open" and st["trade"] == "general" and st["estimate"] == {"price": 3385, "range": [2915, 3865]} and st["photos"] == 2 and len(st["picks"]) == 2
    assert st["rooms"] == [{"name": "Kitchen", "range": [1195, 1290]}, {"name": "Den", "range": [1720, 2575]}]
    # the pro's page: every room with its own file, under the name it has in the project, and the project's name
    listed = c.get("/api/match/admin/jobs", headers=OWNER).get_json()["jobs"][0]
    assert listed["rooms"] == 2 and listed["estimate"]["price"] == 3385
    link = listed["picks"][0]["token"]
    v = c.get("/api/match/pick/" + link).get_json()
    job = v["job"]
    assert v["state"] == "open" and v["photos"] == 2 and v["first_name"] == "Dana" and v["town"] == "East Windsor" and v["customer"] is None      # a first name and a town, as for any request
    assert job["project"] == {"name": "Maple Street", "rooms": 2} and job["price"] == 3385 and job["range"] == [2915, 3865]
    assert [x["name"] for x in job["rooms"]] == ["Kitchen", "Den"]
    k, f = job["rooms"]
    assert k["price"] == 1245 and k["range"] == [1195, 1290] and k["scope"]["walls"] is True and k["sheen"] == "Eggshell" and k["colors"] == [{"where": "Walls", "name": "Sage", "hex": "#b7c1a8"}]
    assert k["dimensions"]["A"] == 362.5 and k["size_source"] == "photos" and k["preview"] == "paint" and k["lines"] == PAINT["lines"]
    assert f["price"] == 2140 and f["scope"] == {s: s == "move" for s in ("walls", "ceiling", "trim", "doors", "move", "supply")} and f["preview"] == "ai" and f["wants"] == FLOOR["wants"]
    assert [x["label"] for x in f["lines"]] == ["New floor: oak hardwood", "Taking out the old carpet"] and f["colors"] == []
    # a job page a browser still holds from before V51 reads the keys a one-room file has: they are all there, with a line for each room
    assert job["lines"] == [{"label": "Kitchen", "sub": "", "range": [1195, 1290]}, {"label": "Den", "sub": "", "range": [1720, 2575]}]
    assert job["scope"] == {s: False for s in ("walls", "ceiling", "trim", "doors", "move", "supply")} and job["colors"] == [] and job["wants"] == [] and set(job["dimensions"].values()) == {None}
    # each room's pictures are the ones kept with it: the room as it stands, and the photo it began as
    for n, color in ((0, KITCHEN), (1, DEN)):
        for token in (link, d["token"]):
            got = c.get("/api/match/photo/%s/%d/painted" % (token, n))
            assert got.status_code == 200 and got.mimetype == "image/jpeg" and near(color_of(got), color), (n, color_of(got))
        assert near(color_of(c.get("/api/match/photo/%s/%d/before" % (link, n))), (200, 196, 185))
    assert c.get("/api/match/photo/%s/2/painted" % link).status_code == 404
    # the reply is one price for all of it
    assert c.post("/api/match/pick/%s/reply" % link, json={"answer": "accept"}).get_json()["reply"]["price"] == 3385
    assert c.post("/api/match/pick/%s/reply" % link, json={"answer": "counter", "price": 3600, "note": "Both rooms in one week."}).get_json()["reply"] ["price"] == 3600
    assert c.get("/api/match/jobs/" + d["token"]).get_json()["picks"][0]["price"] == 3600
    # the request knows its project and its account, for showing replies inside the project
    with M.engine().connect() as conn:
        row = conn.execute(sa.select(M.jobs.c.project_id, M.jobs.c.user_id)).first()
        assert row.project_id == pid and row.user_id == conn.execute(sa.select(AC.users.c.id)).scalar()


def test_the_request_is_a_copy_and_outlives_changes_to_the_project(c):
    dana = sign_in(c, "dana@example.com")
    pro = contractor(c, "Cedar Lane Builders")
    pid, (kitchen, den) = project(c, dana)
    token = send(c, dana, pid, [{"id": den, "job": FLOOR}, {"id": kitchen, "job": PAINT}], painters=[pro]).get_json()["token"]      # in the order chosen
    link = c.get("/api/match/admin/jobs", headers=OWNER).get_json()["jobs"][0]["picks"][0]["token"]
    # afterwards: a room is renamed, its picture changes, the other room is removed
    assert c.post("/api/account/rooms/%d" % den, json={"name": "Office"}, headers=dana).status_code == 200
    assert c.post("/api/account/rooms/%d/parts/look" % den, json={"img": jpeg((250, 0, 0))}, headers=dana).status_code == 200
    assert c.post("/api/account/rooms/%d/delete" % kitchen, json={}, headers=dana).status_code == 200
    job = c.get("/api/match/pick/" + link).get_json()["job"]
    assert [x["name"] for x in job["rooms"]] == ["Den", "Kitchen"] and job["price"] == 3385
    assert near(color_of(c.get("/api/match/photo/%s/0/painted" % link)), DEN) and near(color_of(c.get("/api/match/photo/%s/1/painted" % link)), KITCHEN)
    # the project is deleted: the request stands, and no longer points at a project
    assert c.post("/api/account/projects/%d/delete" % pid, json={}, headers=dana).status_code == 200
    assert c.get("/api/match/jobs/" + token).get_json()["estimate"]["price"] == 3385 and c.get("/api/match/photo/%s/0/painted" % token).status_code == 200
    with M.engine().connect() as conn:
        row = conn.execute(sa.select(M.jobs.c.project_id, M.jobs.c.user_id)).first()
        assert row.project_id is None and row.user_id is not None
    # the account is deleted: the request is tied to no account, and can still be withdrawn from its own page
    assert c.post("/api/account/delete", json={"confirm": "dana@example.com"}, headers=dana).status_code == 200
    with M.engine().connect() as conn:
        assert tuple(conn.execute(sa.select(M.jobs.c.project_id, M.jobs.c.user_id)).first()) == (None, None)
    assert c.post("/api/match/jobs/%s/cancel" % token).status_code == 200 and c.get("/api/match/photo/%s/0/painted" % token).status_code == 410


def test_who_may_send_and_what_is_refused_with_nothing_written(c):
    dana, eve = sign_in(c, "dana@example.com"), sign_in(c, "eve@example.com")
    pro = contractor(c, "Cedar Lane Builders")
    pid, (kitchen, den, hall) = project(c, dana, also=("Hall",))
    other, (theirs,) = project(c, eve, sendable=("Porch",))
    two = [{"id": kitchen, "job": PAINT}, {"id": den, "job": FLOOR}]
    ok = dict(painters=[pro])
    refused = lambda r, code, words: r.status_code == code and words in r.get_json()["error"]
    # who: signed in, with the access code while the preview is private, and only for a project of their own
    assert refused(send(c, {k: v for k, v in dana.items() if k != "X-Account"}, pid, two, **ok), 401, "Sign in first")
    assert refused(send(c, {"X-Account": dana["X-Account"]}, pid, two, **ok), 401, "access token")
    assert refused(send(c, eve, pid, two, **ok), 404, "That project was not found") and refused(send(c, dana, other, two, **ok), 404, "That project was not found")
    assert refused(send(c, dana, 999, two, **ok), 404, "That project was not found")
    # which rooms: one to ten, each once, each of this project, each with the pictures a request goes out with
    for rooms in ([], "all", None, [kitchen, den], [{"id": "7", "job": PAINT}], [{"id": True, "job": PAINT}], two + [two[0]], [{"id": n, "job": PAINT} for n in range(1, 12)]):
        assert refused(send(c, dana, pid, rooms, **ok), 422, "Choose the rooms to send"), rooms
    assert refused(send(c, dana, pid, two + [{"id": theirs, "job": PAINT}], **ok), 409, "no longer in this project")
    assert refused(send(c, dana, pid, two + [{"id": 4321, "job": PAINT}], **ok), 409, "no longer in this project")
    r = send(c, dana, pid, two + [{"id": hall, "job": PAINT}], **ok)
    assert refused(r, 409, "“Hall” was saved before pictures were kept for sending. Open it once, then send again.")
    # each room needs its estimate
    assert refused(send(c, dana, pid, [two[0], {"id": den, "job": {k: v for k, v in FLOOR.items() if k != "range"}}], **ok), 422, "no estimate")
    assert refused(send(c, dana, pid, [two[0], {"id": den}], **ok), 422, "job file is missing")
    # the same checks as for one room: a yes, where a reply goes, who it goes to
    assert refused(send(c, dana, pid, two, agree=False, **ok), 422, "Say yes to sharing your project with the general contractors you picked")
    assert refused(send(c, dana, pid, two, phone="", email="", **ok), 422, "Give a phone number or an email so the general contractor you choose can reach you")
    assert refused(send(c, dana, pid, two), 422, "Pick one to 3 general contractors") and refused(send(c, dana, pid, two, painters=[pro, pro]), 422, "Pick one to 3")
    assert refused(send(c, dana, pid, two, zip="1234", **ok), 422, "zip")
    assert refused(send(c, dana, pid, two, trade="painter", **ok), 422, "no longer available for that zip")      # a general contractor is not a painter
    # a picture kept with a room that is not a picture
    assert c.post("/api/account/rooms/%d/parts/look" % den, json={"img": "data:image/jpeg;base64,AAAA"}, headers=dana).status_code == 200
    assert refused(send(c, dana, pid, two, **ok), 422, "A photo could not be read")
    assert jobs_kept() == (0, 0)
    # with no photo of the room as it began, the room still goes: the look is what matters
    assert c.post("/api/account/rooms/%d/parts/look" % den, json={"img": jpeg(DEN)}, headers=dana).status_code == 200
    assert c.post("/api/account/rooms/%d/parts/index" % den, json={"v": 1, "parts": ["p0", "look"], "state": {}}, headers=dana).status_code == 200
    r = send(c, dana, pid, two, **ok)
    link = c.get("/api/match/admin/jobs", headers=OWNER).get_json()["jobs"][0]["picks"][0]["token"]
    assert r.status_code == 201 and jobs_kept() == (1, 2) and c.get("/api/match/photo/%s/1/before" % link).status_code == 404 and c.get("/api/match/photo/%s/0/before" % link).status_code == 200
    # one room of a project is a request too
    assert send(c, dana, pid, [two[0]], **ok).get_json()["rooms"] == 1


def test_a_request_for_one_room_is_as_it_was(c):
    pro = contractor(c, "Cedar Lane Builders", trade="painter")
    body = {"zip": "08520", "first_name": "Dana", "town": "East Windsor", "phone": "(609) 555-0142", "painters": [pro], "job": PAINT, "photos": [{"painted": jpeg(KITCHEN), "before": jpeg()}], "agree": True}
    r = c.post("/api/match/jobs", json=body, headers=CODE)
    assert r.status_code == 201 and set(r.get_json()) == {"token", "days"}
    st = c.get("/api/match/jobs/" + r.get_json()["token"]).get_json()
    assert st["rooms"] == [] and st["estimate"] == {"price": 1245, "range": [1195, 1290]} and st["photos"] == 1
    listed = c.get("/api/match/admin/jobs", headers=OWNER).get_json()["jobs"][0]
    job = c.get("/api/match/pick/" + listed["picks"][0]["token"]).get_json()["job"]
    assert listed["rooms"] == 0 and "rooms" not in job and "project" not in job and job["price"] == 1245
    assert c.post("/api/match/jobs", json=dict(body, photos=[body["photos"][0]] * 5), headers=CODE).status_code == 422          # still one to four photos here
    with M.engine().connect() as conn:
        assert tuple(conn.execute(sa.select(M.jobs.c.project_id, M.jobs.c.user_id)).first()) == (None, None)


def test_a_room_has_space_for_the_two_pictures_it_is_sent_with(c):
    dana = sign_in(c, "dana@example.com")
    pid, (kitchen,) = project(c, dana, sendable=("Kitchen",))
    # the most a room holds otherwise: the index, the photo and eight AI pictures, the furniture-free picture, what is under moved furniture
    for name in ["p%d" % n for n in range(1, 9)] + ["empty", "stage"]:
        assert c.post("/api/account/rooms/%d/parts/%s" % (kitchen, name), json={"a": 1}, headers=dana).status_code == 200, name
    assert AC.MAX_PARTS == 16
    for spare in ("x1", "x2"):                                             # and two to spare, for a picture on its way in before the index lets an old one go
        assert c.post("/api/account/rooms/%d/parts/%s" % (kitchen, spare), json={"a": 1}, headers=dana).status_code == 200
    r = c.post("/api/account/rooms/%d/parts/x3" % kitchen, json={"a": 1}, headers=dana)
    assert r.status_code == 422 and "as many pictures" in r.get_json()["error"]


def test_a_database_from_before_project_requests_gains_its_columns_and_keeps_its_requests(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(tmp_path / "v50.db")); monkeypatch.setenv("ADMIN_PASSWORD", "owner-password-123"); monkeypatch.setenv("BETA_ACCESS_TOKEN", "t" * 32)
    M._engine = None
    try:
        c = A.app.test_client()
        pro = contractor(c, "Cedar Lane Builders", trade="painter")
        body = {"zip": "08520", "first_name": "Dana", "town": "East Windsor", "phone": "(609) 555-0142", "painters": [pro], "job": PAINT, "photos": [{"painted": jpeg(KITCHEN)}], "agree": True}
        token = c.post("/api/match/jobs", json=body, headers=CODE).get_json()["token"]
        with M.engine().begin() as conn:                                  # as V50 left the table
            conn.execute(sa.text("ALTER TABLE jobs DROP COLUMN project_id")); conn.execute(sa.text("ALTER TABLE jobs DROP COLUMN user_id"))
        M._engine = None                                                  # the server starts again, on V51
        assert {"project_id", "user_id"} <= {col["name"] for col in sa.inspect(M.engine()).get_columns("jobs")}
        st = c.get("/api/match/jobs/" + token).get_json()
        assert st["state"] == "open" and st["estimate"]["price"] == 1245 and st["rooms"] == []
        assert c.post("/api/match/jobs", json=body, headers=CODE).status_code == 201
    finally:
        M._engine = None


def test_a_project_request_sends_its_notices_with_the_rooms_named(c, outbox, monkeypatch):
    """V53: the same notices a one-room request sends, saying it is a project and which rooms."""
    monkeypatch.setenv("EMAIL_KEY", "re_test_key"); monkeypatch.setenv("EMAIL_FROM", "HueQuote <hello@huequote.test>"); monkeypatch.delenv("SITE_URL", raising=False)
    dana = sign_in(c, "dana@example.com")
    pro = contractor(c, "Cedar Lane Builders", email="cedar@example.com", alerts="email")
    pid, (kitchen, den) = project(c, dana)
    outbox.clear()
    token = send(c, dana, pid, [{"id": kitchen, "job": PAINT}, {"id": den, "job": FLOOR}], painters=[pro]).get_json()["token"]
    mine, theirs = outbox
    assert mine["to"] == "dana@example.com" and "your request went to the 1 general contractor you picked. It covers 2 rooms: Kitchen, Den." in mine["text"]
    assert "Your AI estimate is $2,915 to $3,865." in mine["text"] and "https://huequote.com/status.html#" + token in mine["text"]
    assert theirs["to"] == "cedar@example.com" and theirs["subject"] == "New paint and flooring request in East Windsor" and "a project of 2 rooms" in theirs["text"] and "The AI estimate is $3,385." in theirs["text"]
    assert "dana@" not in theirs["text"] + theirs["html"] and token not in theirs["text"] + theirs["html"]
