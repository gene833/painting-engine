"""Checks for the Google top-rated list and the owner's outreach list, with a stand-in Google."""
import os, sys
import pytest
import sqlalchemy as sa

os.environ.setdefault("BETA_ACCESS_TOKEN", "t" * 32)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ai_beta import app as A
from ai_beta import match as M
from ai_beta import places as P
from fake_google import Google, listing, HOME
from test_match import CODE, OWNER, add_painter, request_job, jpeg

KEY = "test-google-key-0000000000"
GOOD = [listing("place-brightside-01", "Brightside Painting", 4.8, 200, phone="(609) 555-0111"),
        listing("place-fivestar-0002", "Five Star Three Reviews", 5.0, 3, phone="(609) 555-0122"),
        listing("place-cedarlane-003", "Cedar Lane Painters", 4.6, 85, at=(40.30, -74.60), phone="(609) 555-0133", credit="Example Data Co"),
        listing("place-nostore-00004", "No Storefront Painting", 4.9, 40, at=None, phone="(609) 555-0144")]
BAD = [listing("place-contractor-05", "General Builders", 4.9, 300, types=("general_contractor", "establishment")),
       listing("place-closed-000006", "Closed Painting", 4.9, 120, status="CLOSED_PERMANENTLY"),
       listing("place-lowrated-0007", "Low Rated Painting", 3.6, 150),
       listing("place-fewreviews-08", "Two Reviews Painting", 5.0, 2),
       listing("place-faraway-00009", "Far Away Painting", 4.9, 500, at=(41.20, -74.53))]


@pytest.fixture
def c(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(tmp_path / "match.db"))
    monkeypatch.setenv("ADMIN_PASSWORD", "owner-password-123")
    monkeypatch.setenv("BETA_ACCESS_TOKEN", "t" * 32)
    monkeypatch.setenv("GOOGLE_PLACES_KEY", KEY)
    monkeypatch.delenv("GOOGLE_DAILY_LOOKUPS", raising=False)
    M._engine = None
    M._fails.clear(); M._looked.clear(); P._centers.clear(); P._used.update(day=None, n=0)
    yield A.app.test_client()
    M._engine = None


@pytest.fixture
def google(monkeypatch):
    def use(listings=GOOD + BAD, **kw):
        g = Google(listings, **kw)
        monkeypatch.setattr(P.requests, "post", g.post)
        monkeypatch.setattr(P.requests, "get", g.get)
        return g
    return use


def shown(c, z="08520"):
    r = c.get("/api/match/painters?zip=" + z, headers=CODE)
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def test_rating_and_review_count_are_ranked_together():
    assert P.score(4.8, 200) > P.score(5.0, 3) and P.score(4.9, 40) > P.score(4.6, 85) > P.score(5.0, 3)
    assert P.score(4.9, 400) > P.score(4.8, 400) and P.score(4.8, 400) > P.score(4.8, 10)


def test_only_real_open_well_reviewed_painters_close_to_the_zip(c, google):
    g = google()
    got = shown(c)["google"]
    assert [p["name"] for p in got] == ["Brightside Painting", "No Storefront Painting", "Cedar Lane Painters", "Five Star Three Reviews"]     # 4.8 from 200 reviews is above 5.0 from 3
    assert set(got[1]) == {"place", "name", "rating", "reviews", "miles", "maps", "credits"}                                               # no phone goes to a customer
    by = {p["name"]: p for p in got}
    assert by["Brightside Painting"]["miles"] == 0 and by["Cedar Lane Painters"]["miles"] in (4, 5) and by["No Storefront Painting"]["miles"] is None
    assert by["Cedar Lane Painters"]["credits"] == ["Example Data Co"] and by["Brightside Painting"]["maps"].startswith("https://maps.google.com/")
    search = [call for call in g.calls if call[0] == "search" and "includedType" in call[1]][0]
    assert search[1]["includedType"] == "painter" and search[1]["strictTypeFiltering"] is True and search[1]["locationBias"]["circle"]["center"] == {"latitude": HOME[0], "longitude": HOME[1]}
    assert "places.attributions" in search[2] and "Phone" not in search[2]                  # third-party credits are asked for; phone numbers are not


TRADES = [listing("place-gsflooring-10", "Garden State Flooring", 4.8, 140, types=("store", "point_of_interest", "establishment")),
          listing("place-carpettile-11", "Windsor Carpet & Tile", 4.6, 77, at=(40.28, -74.55), types=("home_goods_store", "store", "establishment")),
          listing("place-surfaces-0012", "Crafted Surfaces", 4.9, 23, types=("point_of_interest", "establishment"), shown="Flooring contractor"),
          listing("place-bigbox-000013", "Floor Depot Warehouse", 4.4, 2100, types=("hardware_store", "store", "establishment")),
          listing("place-remodel-00014", "Mercer Home Remodeling", 4.7, 88, types=("general_contractor", "point_of_interest", "establishment")),
          listing("place-hardwood-0015", "Hardwood Heroes Contracting", 4.9, 61, types=("general_contractor", "establishment")),
          listing("place-versatile-016", "Do It All Services", 4.9, 300, types=("point_of_interest", "establishment"))]


def test_flooring_companies_are_known_by_name_or_category_words(c, google):
    """Google has no flooring category to ask for, so nothing is asked by type and each result is checked."""
    g = google(GOOD + BAD + TRADES)
    r = c.get("/api/match/painters?zip=08520&trade=flooring", headers=CODE).get_json()
    assert r["trade"] == "flooring" and [p["name"] for p in r["google"]] == ["Hardwood Heroes Contracting", "Garden State Flooring", "Crafted Surfaces", "Windsor Carpet & Tile"]   # not the big-box store, no painters
    search = [call for call in g.calls if call[0] == "search" and not call[1]["textQuery"].endswith(", USA")][0]
    assert search[1]["textQuery"] == "flooring installers near 08520" and "includedType" not in search[1] and "strictTypeFiltering" not in search[1]
    assert "places.primaryTypeDisplayName" in search[2] and "Phone" not in search[2]


def test_general_contractors_are_checked_on_what_google_reports_back(c, google):
    """general_contractor is a category Google returns but does not take in a request."""
    g = google(GOOD + BAD + TRADES)
    r = c.get("/api/match/painters?zip=08520&trade=general", headers=CODE).get_json()
    assert [p["name"] for p in r["google"]] == ["General Builders", "Hardwood Heroes Contracting", "Mercer Home Remodeling"]
    search = [call for call in g.calls if call[0] == "search" and not call[1]["textQuery"].endswith(", USA")][0]
    assert search[1]["textQuery"] == "general contractors near 08520" and "includedType" not in search[1] and "primaryTypeDisplayName" not in search[2]
    # painters are still asked for by Google's own painter category, and get only painters
    assert [p["name"] for p in shown(c)["google"]][:2] == ["Brightside Painting", "No Storefront Painting"]
    assert [call[1].get("includedType") for call in g.calls if call[0] == "search" and not call[1]["textQuery"].endswith(", USA")] == [None, "painter"]


def test_a_flooring_search_google_refuses_is_asked_again_plainly(c, google):
    g = google(TRADES, refuse_option="includePureServiceAreaBusinesses")
    r = c.get("/api/match/painters?zip=08520&trade=flooring", headers=CODE).get_json()
    assert [p["name"] for p in r["google"]] == ["Hardwood Heroes Contracting", "Garden State Flooring", "Windsor Carpet & Tile"]      # without the category words, the name alone decides
    asked = [call for call in g.calls if call[0] == "search" and not call[1]["textQuery"].endswith(", USA")]
    assert len(asked) == 2 and "primaryTypeDisplayName" in asked[0][2] and "primaryTypeDisplayName" not in asked[1][2] and "includePureServiceAreaBusinesses" not in asked[1][1]


def test_a_google_pick_carries_the_jobs_trade_to_outreach_and_to_the_pro_who_joins(c, google):
    google(GOOD + BAD + TRADES)
    job = {"dimensions": {"L": 14, "W": 12, "H": 8}, "scope": {}, "price": 2130, "range": [1465, 2790], "lines": [{"label": "New floor", "sub": "Oak hardwood", "range": [1345, 2520]}]}
    body = {"zip": "08520", "trade": "flooring", "first_name": "Dana", "town": "East Windsor", "phone": "(609) 555-0142", "painters": [], "places": ["place-gsflooring-10"], "job": job,
            "photos": [{"painted": jpeg((90, 120, 95))}], "agree": True}
    r = c.post("/api/match/jobs", json=body, headers=CODE)
    assert r.status_code == 201, r.get_json()
    out = c.get("/api/match/admin/outreach", headers=OWNER).get_json()
    assert out["outreach"][0]["trade"] == "flooring" and out["places"]["place-gsflooring-10"]["name"] == "Garden State Flooring"
    joined = c.post("/api/match/admin/painters", json={"business": "Garden State Flooring LLC", "zips": ["08520"], "towns": [], "verified": True, "trade": "flooring", "place_id": "place-gsflooring-10"}, headers=OWNER)
    assert joined.status_code == 201 and joined.get_json()["painter"]["trade"] == "flooring"
    again = c.get("/api/match/painters?zip=08520&trade=flooring", headers=CODE).get_json()
    assert [p["business"] for p in again["painters"]] == ["Garden State Flooring LLC"] and "Garden State Flooring" not in [p["name"] for p in again["google"]]
    assert c.get("/api/match/admin/google?zip=08520&trade=general", headers=OWNER).get_json()["trade"] == "general"


def test_google_only_fills_a_short_list(c, google):
    g = google()
    assert len(shown(c)["google"]) == 4
    for n in range(3):
        add_painter(c, f"Verified {n} Painting")
    r = shown(c)
    assert len(r["painters"]) == 3 and [p["name"] for p in r["google"]] == ["Brightside Painting", "No Storefront Painting"]     # three verified, so two from Google
    for n in range(3, 5):
        add_painter(c, f"Verified {n} Painting")
    before = len(g.calls)
    r = shown(c)
    assert len(r["painters"]) == 5 and r["google"] == [] and len(g.calls) == before       # five verified: Google is not even asked


def test_no_google_key_means_no_google_list(c, google, monkeypatch):
    g = google()
    monkeypatch.delenv("GOOGLE_PLACES_KEY")
    assert shown(c)["google"] == [] and g.calls == []
    assert request_job(c, [], places=["place-brightside-01"]).status_code == 422
    assert c.get("/healthz").get_json()["google_list"] is False


def test_every_list_is_looked_up_live(c, google):
    g = google()
    shown(c); shown(c); shown(c)
    assert sum(1 for call in g.calls if call[0] == "search" and "includedType" in call[1]) == 3     # ratings are never cached
    assert sum(1 for call in g.calls if call[0] == "search" and "includedType" not in call[1]) == 1  # only the zip's centre point is remembered, in memory


def test_google_trouble_never_breaks_the_painter_screen(c, google, monkeypatch):
    add_painter(c, "Brightside Verified")
    google(error=(403, {"error": {"code": 403, "status": "PERMISSION_DENIED", "message": f"API key {KEY} is not authorized"}}))
    r = shown(c)
    assert [p["business"] for p in r["painters"]] == ["Brightside Verified"] and r["google"] == []
    said = c.get("/api/match/admin/google?zip=08520", headers=OWNER)
    assert said.status_code == 502 and "PERMISSION_DENIED" in said.get_json()["error"] and KEY not in said.get_json()["error"]      # the owner sees Google's reason, never the key
    g = google()
    monkeypatch.setenv("GOOGLE_DAILY_LOOKUPS", "2")
    P._used.update(day=None, n=0)
    assert len(shown(c)["google"]) == 4 and shown(c)["google"] == [] and len(g.calls) == 2   # the daily cap stops calls to Google, not the page


def test_a_zip_google_has_no_point_for_still_gets_a_list(c, google):
    g = google(zips={})
    got = shown(c)["google"]
    assert "Far Away Painting" not in [p["name"] for p in got] and len(got) == 4           # distance is then measured from the middle of the results
    assert "locationBias" not in [call for call in g.calls if "includedType" in call[1]][0][1]


def test_an_option_google_refuses_is_dropped_and_asked_again(c, google):
    g = google(refuse_option="includePureServiceAreaBusinesses")
    assert len(shown(c)["google"]) == 4
    asked = [call[1] for call in g.calls if "includedType" in call[1]]
    assert len(asked) == 2 and "includePureServiceAreaBusinesses" not in asked[1]


def test_a_google_pick_saves_only_the_place_id_and_goes_to_outreach(c, google):
    google()
    mine = add_painter(c, "Hightstown Verified")
    r = request_job(c, [mine["id"]], places=["place-brightside-01", "place-cedarlane-003"])
    assert r.status_code == 201, r.get_json()
    token = r.get_json()["token"]
    # nothing of Google's but the place ID is in the database
    with M.engine().connect() as conn:
        everything = " ".join(str(row) for table in M.md.sorted_tables for row in conn.execute(sa.select(table)))
    assert "place-brightside-01" in everything
    for secret in ("Brightside Painting", "Cedar Lane Painters", "555-0111", "555-0133", "4.8", "maps.google.com", "Example Data Co"):
        assert secret not in everything, secret
    # the customer's status page: no stored name, flagged as from Google
    picks = c.get("/api/match/jobs/" + token).get_json()["picks"]
    assert [(k["business"], k["google"], k["verified"]) for k in picks] == [("Hightstown Verified", False, True), (None, True, False), (None, True, False)]
    # the owner's outreach list: name and phone from Google now, the job link, a status
    assert c.get("/api/match/admin/outreach").status_code == 401
    out = c.get("/api/match/admin/outreach", headers=OWNER).get_json()
    assert out["problem"] is None and len(out["outreach"]) == 2 and {o["status"] for o in out["outreach"]} == {"not_called"}
    row = next(o for o in out["outreach"] if o["place"] == "place-brightside-01")
    assert out["places"]["place-brightside-01"]["name"] == "Brightside Painting" and out["places"]["place-brightside-01"]["phone"] == "(609) 555-0111"
    assert len(row["token"]) >= 32 and row["job"] == {"state": "open", "first_name": "Dana", "town": "East Windsor", "zip": "08520", "sent": row["job"]["sent"], "price": 1245, "rooms": 0}      # (rooms: how many a request for a whole project has, V51; a one-room request has none)
    assert c.get("/api/match/pick/" + row["token"]).get_json()["first_name"] == "Dana"       # that link opens the job file for the painter
    # more than three in all is refused, and so is a made-up place
    assert request_job(c, [mine["id"]], places=["place-brightside-01", "place-cedarlane-003", "place-nostore-00004"]).status_code == 422
    assert request_job(c, [], places=["no"]).status_code == 422 and request_job(c, [], places=["place-brightside-01", "place-brightside-01"]).status_code == 422
    assert request_job(c, [], places=["place-nostore-00004"]).status_code == 201             # Google-list painters alone are fine


def test_outreach_status_called_is_per_job_and_not_interested_is_per_painter(c, google):
    google()
    a = request_job(c, [], places=["place-brightside-01", "place-cedarlane-003"]).get_json()["token"]
    request_job(c, [], places=["place-brightside-01"])
    rows = c.get("/api/match/admin/outreach", headers=OWNER).get_json()["outreach"]
    first = next(o for o in rows if o["place"] == "place-brightside-01")
    assert c.put(f"/api/match/admin/outreach/{first['id']}", json={"status": "called"}).status_code == 401
    assert c.put(f"/api/match/admin/outreach/{first['id']}", json={"status": "called"}, headers=OWNER).status_code == 200
    rows = c.get("/api/match/admin/outreach", headers=OWNER).get_json()["outreach"]
    assert sorted(o["status"] for o in rows if o["place"] == "place-brightside-01") == ["called", "not_called"]
    for bad in ("joined", "maybe", None):
        assert c.put(f"/api/match/admin/outreach/{first['id']}", json={"status": bad}, headers=OWNER).status_code == 422
    assert c.put("/api/match/admin/outreach/99999", json={"status": "called"}, headers=OWNER).status_code == 404
    assert "Brightside Painting" in [p["name"] for p in shown(c)["google"]]
    assert c.put(f"/api/match/admin/outreach/{first['id']}", json={"status": "not_interested"}, headers=OWNER).status_code == 200
    rows = c.get("/api/match/admin/outreach", headers=OWNER).get_json()["outreach"]
    assert {o["status"] for o in rows if o["place"] == "place-brightside-01"} == {"not_interested"} and {o["status"] for o in rows if o["place"] == "place-cedarlane-003"} == {"not_called"}
    assert "Brightside Painting" not in [p["name"] for p in shown(c)["google"]]              # a painter who said no is not offered to customers again
    assert a


def test_joined_turns_a_google_painter_into_one_of_the_owners_painters(c, google):
    google()
    token = request_job(c, [], places=["place-brightside-01"]).get_json()["token"]
    request_job(c, [], places=["place-brightside-01", "place-cedarlane-003"])
    body = {"business": "Brightside Painting LLC", "contact": "Sam", "phone": "609-555-0111", "email": "sam@example.com", "alerts": "text", "zips": ["08520"], "towns": ["East Windsor"], "verified": True}
    assert c.post("/api/match/admin/painters", json={**body, "place_id": "not a place"}, headers=OWNER).status_code == 422
    made = c.post("/api/match/admin/painters", json={**body, "place_id": "place-brightside-01"}, headers=OWNER)
    assert made.status_code == 201 and made.get_json()["painter"]["google"] is True
    assert c.post("/api/match/admin/painters", json={**body, "place_id": "place-brightside-01"}, headers=OWNER).status_code == 409
    rows = c.get("/api/match/admin/outreach", headers=OWNER).get_json()["outreach"]
    joined = [o for o in rows if o["place"] == "place-brightside-01"]
    assert len(joined) == 2 and all(o["status"] == "joined" and o["painter"] == made.get_json()["painter"]["id"] and o["business"] == "Brightside Painting LLC" for o in joined)
    assert c.put(f"/api/match/admin/outreach/{joined[0]['id']}", json={"status": "called"}, headers=OWNER).status_code == 409
    k = c.get("/api/match/jobs/" + token).get_json()["picks"][0]
    assert (k["business"], k["google"], k["verified"]) == ("Brightside Painting LLC", False, True)      # now shown from the owner's own record
    r = shown(c)
    assert [p["business"] for p in r["painters"]] == ["Brightside Painting LLC"] and "Brightside Painting" not in [p["name"] for p in r["google"]]
    again = request_job(c, [], places=["place-brightside-01"])                                # an old screen still holding the Google entry
    with M.engine().connect() as conn:
        last = conn.execute(sa.select(M.picks).order_by(M.picks.c.id.desc())).first()
    assert again.status_code == 201 and last.painter_id == made.get_json()["painter"]["id"] and last.outreach == "joined"


def test_status_page_names_are_live_and_the_phone_comes_only_after_choosing(c, google):
    g = google()
    token = request_job(c, [], places=["place-brightside-01", "place-cedarlane-003"]).get_json()["token"]
    seen = c.get(f"/api/match/jobs/{token}/google").get_json()["places"]
    picks = c.get("/api/match/jobs/" + token).get_json()["picks"]
    assert [seen[str(k["id"])]["name"] for k in picks] == ["Brightside Painting", "Cedar Lane Painters"]
    assert all("phone" not in v for v in seen.values()) and all("nationalPhoneNumber" not in call[2] for call in g.calls if call[0] == "details")
    assert c.get(f"/api/match/jobs/{token}/google").status_code == 429                        # a page cannot make this ask Google over and over
    assert c.get("/api/match/jobs/" + "x" * 32 + "/google").status_code == 404
    links = {o["place"]: o["token"] for o in c.get("/api/match/admin/outreach", headers=OWNER).get_json()["outreach"]}
    assert c.post("/api/match/pick/" + links["place-cedarlane-003"] + "/reply", json={"answer": "counter", "price": 1300}).status_code == 200
    chosen = next(k for k in picks if seen[str(k["id"])]["name"] == "Cedar Lane Painters")
    done = c.post(f"/api/match/jobs/{token}/choose", json={"pick": chosen["id"]}).get_json()
    assert done["state"] == "matched" and done["matched"]["google"] is True and done["matched"]["business"] is None and done["matched"]["phone"] == ""
    after = c.get(f"/api/match/jobs/{token}/google").get_json()["places"]
    assert list(after) == [str(chosen["id"])] and after[str(chosen["id"])]["phone"] == "(609) 555-0133"
    assert c.get("/api/match/pick/" + links["place-cedarlane-003"]).get_json()["customer"]["phone"] == "(609) 555-0142"     # and the painter gets the customer's
    assert c.get("/api/match/pick/" + links["place-brightside-01"]).get_json()["customer"] is None


def test_owner_can_check_what_google_returns(c, google, monkeypatch):
    google()
    assert c.get("/api/match/admin/google?zip=08520").status_code == 401
    r = c.get("/api/match/admin/google?zip=08520", headers=OWNER).get_json()
    assert [p["name"] for p in r["results"]][:2] == ["Brightside Painting", "No Storefront Painting"] and r["used_today"] == 2 and r["daily_limit"] == 150
    assert c.get("/api/match/admin/google?zip=85", headers=OWNER).status_code == 422
    monkeypatch.delenv("GOOGLE_PLACES_KEY")
    assert c.get("/api/match/admin/google?zip=08520", headers=OWNER).status_code == 503


def test_a_listing_google_no_longer_has_does_not_break_the_outreach_list(c, google):
    google()
    request_job(c, [], places=["place-brightside-01", "place-gone-00000010"])
    out = c.get("/api/match/admin/outreach", headers=OWNER).get_json()
    assert out["problem"] is None and out["places"]["place-gone-00000010"] is None and out["places"]["place-brightside-01"]["name"] == "Brightside Painting"
    google(error=(403, {"error": {"status": "PERMISSION_DENIED", "message": "Billing is not enabled"}}))
    out = c.get("/api/match/admin/outreach", headers=OWNER).get_json()
    assert "Billing is not enabled" in out["problem"] and len(out["outreach"]) == 2          # the lines and job links still show


OLD_TABLES = """
CREATE TABLE painters (id INTEGER PRIMARY KEY, business VARCHAR(120) NOT NULL, contact VARCHAR(80) NOT NULL, phone VARCHAR(40) NOT NULL, email VARCHAR(160) NOT NULL, alerts VARCHAR(10) NOT NULL,
  zips JSON NOT NULL, towns JSON NOT NULL, reg_no VARCHAR(40) NOT NULL, insured BOOLEAN NOT NULL, verified BOOLEAN NOT NULL, active BOOLEAN NOT NULL, notes TEXT NOT NULL, created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL);
CREATE TABLE jobs (id INTEGER PRIMARY KEY, token VARCHAR(64) NOT NULL UNIQUE, created_at DATETIME NOT NULL, expires_at DATETIME NOT NULL, zip VARCHAR(5) NOT NULL, first_name VARCHAR(40) NOT NULL, town VARCHAR(60) NOT NULL,
  phone VARCHAR(40) NOT NULL, email VARCHAR(160) NOT NULL, status VARCHAR(12) NOT NULL, matched_pick INTEGER, matched_at DATETIME, details JSON NOT NULL, photo_count INTEGER NOT NULL);
CREATE TABLE job_photos (id INTEGER PRIMARY KEY, job_id INTEGER NOT NULL REFERENCES jobs(id), n INTEGER NOT NULL, painted BLOB, before BLOB);
CREATE TABLE picks (id INTEGER PRIMARY KEY, job_id INTEGER NOT NULL REFERENCES jobs(id), painter_id INTEGER REFERENCES painters(id), token VARCHAR(64) NOT NULL UNIQUE, created_at DATETIME NOT NULL, viewed_at DATETIME,
  answer VARCHAR(10), price INTEGER, note TEXT NOT NULL, replied_at DATETIME);
INSERT INTO painters VALUES (1, 'Earlier Painting', 'Pat', '(609) 555-0100', '', 'none', '["08520"]', '["East Windsor"]', '', 0, 1, 1, '', '2026-12-23 10:00:00', '2026-12-23 10:00:00');
INSERT INTO jobs VALUES (1, 'earlierjobtoken0000000000000000a', '2026-12-23 11:00:00', '2099-01-01 00:00:00', '08520', 'Dana', 'East Windsor', '(609) 555-0142', '', 'open', NULL, NULL, '{"price": 1245, "range": [1195, 1290]}', 0);
INSERT INTO picks VALUES (1, 1, 1, 'earlierpicktoken000000000000000a', '2026-12-23 11:00:00', NULL, NULL, NULL, '', NULL);
"""


def test_a_database_from_the_earlier_version_gets_the_new_columns(c, google, tmp_path, monkeypatch):
    import sqlite3
    path = tmp_path / "earlier.db"
    with sqlite3.connect(path) as db:
        db.executescript(OLD_TABLES)
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(path))
    M._engine = None
    google()
    r = shown(c)                                                                            # the first request opens the database and updates it
    assert [p["business"] for p in r["painters"]] == ["Earlier Painting"] and len(r["google"]) == 4
    old = c.get("/api/match/jobs/earlierjobtoken0000000000000000a").get_json()
    assert old["state"] == "open" and [(k["business"], k["google"]) for k in old["picks"]] == [("Earlier Painting", False)]
    assert request_job(c, [1], places=["place-brightside-01"]).status_code == 201
    M._engine = None
    assert len(shown(c)["painters"]) == 1                                                    # opening it again changes nothing
    cols = {row[1] for row in sqlite3.connect(path).execute("PRAGMA table_info(picks)")}
    assert {"place_id", "outreach"} <= cols
    # a pro and a job from before trades are a painter and a paint job
    for table in ("painters", "jobs"):
        assert "trade" in {row[1] for row in sqlite3.connect(path).execute("PRAGMA table_info(%s)" % table)}
    assert r["painters"][0]["trade"] == "painter" and old["trade"] == "painter" and shown(c)["trade"] == "painter"
    assert c.get("/api/match/painters?zip=08520&trade=flooring", headers=CODE).get_json()["painters"] == []
