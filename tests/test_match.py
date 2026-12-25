"""Checks for the painter-matching loop, on a throwaway database."""
import base64, datetime, io, os, sys
import numpy as np
import pytest
import sqlalchemy as sa
from PIL import Image

os.environ.setdefault("BETA_ACCESS_TOKEN", "t" * 32)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ai_beta import app as A
from ai_beta import match as M

CODE = {"Authorization": "Bearer " + os.environ["BETA_ACCESS_TOKEN"]}
OWNER = {"Authorization": "Bearer owner-password-123"}


def jpeg(color=(120, 140, 110), size=(640, 480)):
    out = io.BytesIO()
    Image.fromarray(np.full(size[::-1] + (3,), color, np.uint8)).save(out, "JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()


JOB = {"dimensions": {"L": 12, "W": 14, "H": 8, "D": 2, "V": 1, "P": 52, "A": 362.5, "C": 168, "T": 46, "verified": False},
       "scope": {"walls": True, "ceiling": False, "trim": False, "doors": False, "move": False, "supply": False}, "sheen": "Eggshell",
       "price": 1245, "range": [1195, 1290], "colors": [{"where": "Walls", "name": "Sage", "hex": "#b7c1a8"}]}


@pytest.fixture
def c(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(tmp_path / "match.db"))
    monkeypatch.setenv("ADMIN_PASSWORD", "owner-password-123")
    monkeypatch.setenv("BETA_ACCESS_TOKEN", "t" * 32)
    M._engine = None
    M._fails.clear()
    yield A.app.test_client()
    M._engine = None


def add_painter(c, business, zips=("08520",), **kw):
    body = {"business": business, "contact": business.split()[0], "phone": "609-555-01" + str(10 + len(business))[-2:], "email": business.split()[0].lower() + "@example.com",
            "alerts": "email", "zips": list(zips), "towns": ["East Windsor"], "reg_no": "13VH0000000", "insured": True, "verified": True, **kw}
    r = c.post("/api/match/admin/painters", json=body, headers=OWNER)
    assert r.status_code == 201, r.get_json()
    return r.get_json()["painter"]


def request_job(c, painters, **over):
    body = {"zip": "08520", "first_name": "Dana", "town": "East Windsor", "phone": "(609) 555-0142", "email": "dana@example.com", "painters": painters, "job": JOB,
            "photos": [{"painted": jpeg((90, 120, 95)), "before": jpeg((200, 196, 185))}], "agree": True, **over}
    return c.post("/api/match/jobs", json=body, headers=CODE)


@pytest.fixture
def loop(c):
    """Three verified painters and one open request sent to all three."""
    ps = [add_painter(c, name) for name in ("Brightside Painting", "Cedar Lane Painters", "Hightstown Paint Co")]
    r = request_job(c, [p["id"] for p in ps])
    assert r.status_code == 201, r.get_json()
    token = r.get_json()["token"]
    jobs = c.get("/api/match/admin/jobs", headers=OWNER).get_json()["jobs"]
    links = [k["token"] for k in jobs[0]["picks"]]
    return c, token, links, ps


def test_matching_is_off_until_a_database_is_set(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    M._engine = None
    c = A.app.test_client()
    r = c.get("/api/match/painters?zip=08520", headers=CODE)
    assert r.status_code == 503 and "not set up yet" in r.get_json()["error"]
    assert c.get("/api/match/admin/painters", headers=OWNER).status_code == 503
    h = c.get("/healthz").get_json()
    assert h["matching"] is False and h["owner_page"] is False and h["status"] == "ok"      # the rest of the app is unaffected


def test_owner_page_needs_the_owner_password(c):
    assert c.get("/api/match/admin/painters").status_code == 401
    assert c.get("/api/match/admin/painters", headers=CODE).status_code == 401              # the tester access code is not the owner password
    assert c.get("/api/match/admin/jobs", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert c.get("/api/match/admin/painters", headers=OWNER).status_code == 200
    for _ in range(7):                                                                       # ten wrong tries in all, counting the three above
        c.get("/api/match/admin/painters", headers={"Authorization": "Bearer guess"})
    assert c.get("/api/match/admin/painters", headers=OWNER).status_code == 429             # a pause, even for the right password
    M._fails.clear()
    for n in range(40):                                                                      # guessing from many addresses is stopped too
        c.get("/api/match/admin/painters", headers={"Authorization": "Bearer guess", "X-Forwarded-For": f"10.0.0.{n}"})
    assert c.get("/api/match/admin/painters", headers={**OWNER, "X-Forwarded-For": "10.9.9.9"}).status_code == 429


def test_owner_adds_and_edits_painters(c):
    p = add_painter(c, "Brightside Painting", zips=["08520", "08512", "08520"])
    assert p["zips"] == ["08520", "08512"] and p["phone"] == "(609) 555-0129" and p["verified"] is True and p["active"] is True
    bad = lambda **kw: c.post("/api/match/admin/painters", json={"business": "X", "zips": ["08520"], "towns": [], **kw}, headers=OWNER)
    assert bad(business="").status_code == 422 and bad(zips=["8520"]).status_code == 422 and bad(phone="12345").status_code == 422 and bad(email="nope").status_code == 422
    assert bad(alerts="text").status_code == 422                                              # text alerts need a phone number
    r = c.put(f"/api/match/admin/painters/{p['id']}", json={"verified": False, "notes": "Call back in March"}, headers=OWNER)
    assert r.status_code == 200 and r.get_json()["painter"]["verified"] is False and r.get_json()["painter"]["business"] == "Brightside Painting"
    assert c.put("/api/match/admin/painters/999", json={"verified": True}, headers=OWNER).status_code == 404
    assert [x["business"] for x in c.get("/api/match/admin/painters", headers=OWNER).get_json()["painters"]] == ["Brightside Painting"]


def test_customers_see_only_verified_painters_who_cover_the_zip(c):
    add_painter(c, "Brightside Painting")
    add_painter(c, "Not Verified Yet", verified=False)
    add_painter(c, "Other Town Painting", zips=["07030"])
    add_painter(c, "Paused Painting", active=False)
    assert c.get("/api/match/painters?zip=08520").status_code == 401                         # still behind the access code
    r = c.get("/api/match/painters?zip=08520", headers=CODE).get_json()
    assert [p["business"] for p in r["painters"]] == ["Brightside Painting"] and r["limit"] == 3
    shown = r["painters"][0]
    assert set(shown) == {"id", "business", "trade", "verified", "towns", "insured", "registered"}    # no phone, email or notes
    assert c.get("/api/match/painters?zip=abc", headers=CODE).status_code == 422


def test_each_trade_has_its_own_list(c):
    """Paint alone goes to painters, a floor alone to flooring companies, and both to general contractors."""
    paint = add_painter(c, "Brightside Painting")                                             # no trade given: a painter, as every pro was before trades
    floor = add_painter(c, "Garden State Flooring", trade="flooring")
    both = add_painter(c, "Mercer Home Remodeling", trade="general")
    assert [paint["trade"], floor["trade"], both["trade"]] == ["painter", "flooring", "general"]
    names = lambda q: [p["business"] for p in c.get("/api/match/painters?zip=08520" + q, headers=CODE).get_json()["painters"]]
    assert names("") == ["Brightside Painting"] and names("&trade=painter") == ["Brightside Painting"]
    assert names("&trade=flooring") == ["Garden State Flooring"] and names("&trade=general") == ["Mercer Home Remodeling"]
    assert names("&trade=plumber") == ["Brightside Painting"]                                 # anything unknown is read as painter
    assert c.get("/api/match/painters?zip=08520&trade=flooring", headers=CODE).get_json()["trade"] == "flooring"
    # the owner can move a pro to another trade
    r = c.put("/api/match/admin/painters/%d" % paint["id"], json={"trade": "general"}, headers=OWNER).get_json()["painter"]
    assert r["trade"] == "general" and names("") == [] and names("&trade=general") == ["Brightside Painting", "Mercer Home Remodeling"]


def test_a_job_goes_only_to_pros_of_its_trade_and_keeps_the_estimate_line_by_line(c):
    paint = add_painter(c, "Brightside Painting")
    floor = add_painter(c, "Garden State Flooring", trade="flooring")
    other = add_painter(c, "Windsor Carpet", trade="flooring")
    assert request_job(c, [paint["id"]], trade="flooring").status_code == 422                 # a painter cannot be sent a flooring job
    assert request_job(c, [floor["id"]]).status_code == 422                                   # nor a flooring company a paint job
    lines = [{"label": "New floor", "sub": "Walnut hardwood, about 168 sq ft installed", "range": [1345, 2520]},
             {"label": "Taking out the old carpet", "sub": "about 168 sq ft, hauled away", "range": [120, 270]},
             {"label": "Stairs", "sub": "about 13 steps: tile stairs are priced on site", "range": None},
             {"label": "Backwards", "sub": "", "range": [500, 100]}, {"label": "", "range": [1, 2]}, "not a line"]
    job = {"dimensions": {"L": 14, "W": 12, "H": 8}, "scope": {"move": True}, "sheen": "", "price": 2130, "range": [1465, 2790], "colors": [], "lines": lines, "extra": "dropped"}
    r = request_job(c, [floor["id"], other["id"]], trade="flooring", job=job)
    assert r.status_code == 201, r.get_json()
    token = r.get_json()["token"]
    seen = c.get("/api/match/jobs/" + token).get_json()
    assert seen["trade"] == "flooring" and seen["estimate"] == {"price": 2130, "range": [1465, 2790]}
    listed = c.get("/api/match/admin/jobs", headers=OWNER).get_json()["jobs"][0]
    assert listed["trade"] == "flooring"
    view = c.get("/api/match/pick/" + listed["picks"][0]["token"]).get_json()
    assert view["trade"] == "flooring" and "extra" not in view["job"]
    assert view["job"]["lines"] == [{"label": "New floor", "sub": "Walnut hardwood, about 168 sq ft installed", "range": [1345, 2520]},
                                    {"label": "Taking out the old carpet", "sub": "about 168 sq ft, hauled away", "range": [120, 270]},
                                    {"label": "Stairs", "sub": "about 13 steps: tile stairs are priced on site", "range": None},
                                    {"label": "Backwards", "sub": "", "range": None}]
    assert view["job"]["scope"] == {"walls": False, "ceiling": False, "trim": False, "doors": False, "move": True, "supply": False}
    # the reply and the choice work as for a painter, and the one not chosen is told in the trade's own words
    assert c.post("/api/match/pick/" + listed["picks"][0]["token"] + "/reply", json={"answer": "accept"}).get_json()["reply"]["price"] == 2130
    assert c.post("/api/match/jobs/" + token + "/choose", json={"pick": listed["picks"][0]["id"]}).status_code == 200
    assert c.get("/api/match/pick/" + listed["picks"][1]["token"]).get_json()["why"] == "The customer chose another flooring company."
    # a paint job says nothing about lines it never had, and stays a painter's job
    old = request_job(c, [paint["id"]])
    assert old.status_code == 201 and c.get("/api/match/jobs/" + old.get_json()["token"]).get_json()["trade"] == "painter"
    assert c.get("/api/match/admin/jobs", headers=OWNER).get_json()["jobs"][0]["trade"] == "painter"


def test_a_request_needs_consent_contact_and_one_to_three_painters(c):
    ps = [add_painter(c, n) for n in ("A Painting", "B Painting", "C Painting", "D Painting")]
    ids = [p["id"] for p in ps]
    far = add_painter(c, "Far Away Painting", zips=["07030"])
    assert request_job(c, ids[:1]).status_code == 201
    assert c.post("/api/match/jobs", json={}).status_code == 401
    for over in ({"agree": False}, {"painters": ids}, {"painters": []}, {"painters": [ids[0], ids[0]]}, {"painters": [far["id"]]}, {"painters": [9999]}, {"phone": "", "email": ""},
                 {"first_name": ""}, {"town": ""}, {"zip": "8520"}, {"photos": []}, {"photos": [{"painted": "data:image/png;base64,AAAA"}]}, {"job": {"price": "free"}}):
        r = request_job(c, over.pop("painters", ids[:2]), **over)
        assert r.status_code == 422, over
    assert request_job(c, ids[:2], phone="").status_code == 201                               # an email alone is enough


def test_a_painter_sees_the_job_but_not_who_to_call(loop):
    c, token, links, ps = loop
    r = c.get("/api/match/pick/" + links[0])
    assert r.status_code == 200
    view = r.get_json()
    assert view["state"] == "open" and view["first_name"] == "Dana" and view["town"] == "East Windsor" and view["customer"] is None
    assert view["job"]["price"] == 1245 and view["job"]["colors"][0]["name"] == "Sage" and view["photos"] == 1
    raw = r.get_data(as_text=True)
    assert "555-0142" not in raw and "dana@example.com" not in raw                            # no phone or email anywhere in what a painter gets
    img = c.get(f"/api/match/photo/{links[0]}/0/painted")
    assert img.status_code == 200 and img.mimetype == "image/jpeg" and Image.open(io.BytesIO(img.data)).size == (640, 480)
    assert c.get(f"/api/match/photo/{links[0]}/0/before").status_code == 200
    assert c.get(f"/api/match/photo/{links[0]}/3/painted").status_code == 404
    assert c.get("/api/match/pick/" + "x" * 32).status_code == 404 and c.get("/api/match/photo/" + "x" * 32 + "/0/painted").status_code == 404
    status = c.get("/api/match/jobs/" + token).get_json()
    assert [k["opened"] for k in status["picks"]] == [True, False, False]                     # the customer sees who has opened it


def test_the_three_replies(loop):
    c, token, links, ps = loop
    say = lambda link, **body: c.post(f"/api/match/pick/{link}/reply", json=body)
    assert say(links[0], answer="maybe").status_code == 422
    assert say(links[0], answer="counter").status_code == 422 and say(links[0], answer="counter", price=10).status_code == 422
    assert say(links[0], answer="visit", note="x" * 501).status_code == 422
    assert say(links[0], answer="accept", note="Can start in two weeks").get_json()["reply"]["price"] == 1245     # the AI estimate becomes their price
    assert say(links[1], answer="counter", price=1400.4).get_json()["reply"]["price"] == 1400
    third = say(links[2], answer="visit").get_json()["reply"]
    assert (third["answer"], third["price"], third["note"]) == ("visit", None, "") and third["replied"].endswith("Z")
    assert say(links[1], answer="counter", price=1350).get_json()["reply"]["price"] == 1350   # a reply can be changed while the request is open
    picks = c.get("/api/match/jobs/" + token).get_json()["picks"]
    assert [(k["business"], k["answer"], k["price"], k["note"]) for k in picks] == [("Brightside Painting", "accept", 1245, "Can start in two weeks"), ("Cedar Lane Painters", "counter", 1350, ""), ("Hightstown Paint Co", "visit", None, "")]


def test_choosing_a_painter_shares_contact_details_both_ways_only_then(loop):
    c, token, links, ps = loop
    status = c.get("/api/match/jobs/" + token).get_json()
    assert status["state"] == "open" and status["matched"] is None
    raw = c.get("/api/match/jobs/" + token).get_data(as_text=True)
    assert "555-01" not in raw and "@example.com" not in raw                                  # the customer has no painter's contact details yet
    first = status["picks"][0]["id"]
    assert c.post(f"/api/match/jobs/{token}/choose", json={"pick": first}).status_code == 422       # not before that painter has replied
    c.post(f"/api/match/pick/{links[0]}/reply", json={"answer": "accept"})
    assert c.post(f"/api/match/jobs/{token}/choose", json={"pick": 99999}).status_code == 422
    done = c.post(f"/api/match/jobs/{token}/choose", json={"pick": first})
    assert done.status_code == 200
    m = done.get_json()["matched"]
    assert done.get_json()["state"] == "matched" and m["business"] == "Brightside Painting" and m["phone"] == ps[0]["phone"] and m["email"] == ps[0]["email"]
    chosen = c.get("/api/match/pick/" + links[0]).get_json()
    assert chosen["state"] == "chosen" and chosen["customer"] == {"first_name": "Dana", "town": "East Windsor", "phone": "(609) 555-0142", "email": "dana@example.com"}
    other = c.get("/api/match/pick/" + links[1])
    assert other.get_json()["state"] == "closed" and other.get_json()["why"] == "The customer chose another painter." and other.get_json()["job"] is None and other.get_json()["customer"] is None
    assert "555-0142" not in other.get_data(as_text=True)
    assert c.get(f"/api/match/photo/{links[1]}/0/painted").status_code == 410 and c.get(f"/api/match/photo/{links[0]}/0/painted").status_code == 200
    assert c.post(f"/api/match/pick/{links[1]}/reply", json={"answer": "accept"}).status_code == 409
    assert c.post(f"/api/match/jobs/{token}/choose", json={"pick": first}).status_code == 409 and c.post(f"/api/match/jobs/{token}/cancel").status_code == 409


def test_cancelling_withdraws_the_request_and_removes_what_was_shared(loop):
    c, token, links, ps = loop
    assert c.post(f"/api/match/jobs/{token}/cancel").get_json()["state"] == "cancelled"
    view = c.get("/api/match/pick/" + links[0]).get_json()
    assert view["state"] == "closed" and view["why"] == "The customer withdrew this request." and view["job"] is None
    assert c.get(f"/api/match/photo/{token}/0/painted").status_code == 410
    with M.engine().connect() as conn:
        job = conn.execute(sa.select(M.jobs)).first()
        assert job.phone == "" and job.email == "" and conn.execute(sa.select(sa.func.count()).select_from(M.photos)).scalar() == 0


def test_requests_close_after_thirty_days(loop):
    c, token, links, ps = loop
    assert c.get("/api/match/jobs/" + token).get_json()["expires"] > c.get("/api/match/jobs/" + token).get_json()["created"]
    with M.engine().begin() as conn:
        conn.execute(sa.update(M.jobs).values(expires_at=M.now() - datetime.timedelta(hours=1)))
    assert c.get("/api/match/jobs/" + token).get_json()["state"] == "expired"
    assert c.get("/api/match/pick/" + links[0]).get_json()["why"] == "This request has expired."
    assert c.get(f"/api/match/photo/{links[0]}/0/painted").status_code == 410
    assert c.post(f"/api/match/pick/{links[0]}/reply", json={"answer": "accept"}).status_code == 409
    c.get("/api/match/admin/jobs", headers=OWNER)                                             # looking at the jobs list clears out what has expired
    with M.engine().connect() as conn:
        job = conn.execute(sa.select(M.jobs)).first()
        assert job.phone == "" and job.email == "" and conn.execute(sa.select(sa.func.count()).select_from(M.photos)).scalar() == 0


def test_owner_sees_jobs_with_links_and_replies(loop):
    c, token, links, ps = loop
    c.post(f"/api/match/pick/{links[1]}/reply", json={"answer": "counter", "price": 1500, "note": "Ceilings are high"})
    job = c.get("/api/match/admin/jobs", headers=OWNER).get_json()["jobs"][0]
    assert job["token"] == token and job["state"] == "open" and job["first_name"] == "Dana" and job["estimate"]["price"] == 1245
    assert [(k["business"], k["answer"], k["price"]) for k in job["picks"]] == [("Brightside Painting", None, None), ("Cedar Lane Painters", "counter", 1500), ("Hightstown Paint Co", None, None)]
    assert len({k["token"] for k in job["picks"]} | {token}) == 4 and all(len(t) >= 32 for t in links + [token])      # every link is its own long code


def test_job_file_keeps_only_what_it_should():
    d = M.clean_details({**JOB, "rates": {"wall": 1.2}, "secret": "x", "colors": JOB["colors"] + [{"where": "Trim", "name": "<b>", "hex": "red"}]})
    assert set(d) == {"dimensions", "measured", "scope", "sheen", "price", "range", "colors", "size_source", "noticed", "wants", "preview", "lines"} and len(d["colors"]) == 1 and d["lines"] == []      # the owner's rates never go to a painter
    assert d["size_source"] == "rough" and d["noticed"] == []
    seen = M.clean_details({**JOB, "size_source": "photos", "noticed": ["2 small holes, left wall", 7, "x" * 300 if False else "Tray ceiling", ""]})
    assert seen["size_source"] == "photos" and seen["noticed"] == ["2 small holes, left wall", "Tray ceiling"]
    assert M.clean_details({**JOB, "size_source": "guessed"})["size_source"] == "rough"
    assert d["wants"] == [] and d["preview"] == "paint"
    look = M.clean_details({**JOB, "wants": ["New flooring: light oak look, about 168 sq ft", 5, " ", "x" * 400], "preview": "ai"})
    assert look["preview"] == "ai" and look["wants"][0].startswith("New flooring") and len(look["wants"]) == 2 and len(look["wants"][1]) <= 140
    assert M.clean_details({**JOB, "preview": "<script>"})["preview"] == "paint"
    with pytest.raises(M.Refused):
        M.clean_details({**JOB, "range": [1, "2"]})


def test_pages_are_served_for_local_runs(c):
    for name in ("status.html", "job.html", "admin.html", "match.css"):
        assert c.get("/" + name).status_code == 200, name
    assert c.get("/secrets.html").status_code == 404
