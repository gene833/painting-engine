"""Checks for the notices by email (V53): who is told what when a request is made, answered and decided; what no
notice may carry; and that a notice which cannot be sent never gets in the way. With a stand-in Google and with
the email service stood in for (tests/conftest.py)."""
import pytest
import sqlalchemy as sa
from test_places import c, google                                    # noqa: F401 (fixtures)
from test_match import CODE, OWNER, add_painter, request_job
from ai_beta import app as A
from ai_beta import match as M
from ai_beta import mail
from ai_beta import notices as N

SITE = "https://huequote.com"


@pytest.fixture
def on(monkeypatch):
    """The email service is connected, as on the live server."""
    monkeypatch.setenv("EMAIL_KEY", "re_test_key"); monkeypatch.setenv("EMAIL_FROM", "HueQuote <hello@huequote.test>")
    monkeypatch.delenv("OWNER_EMAIL", raising=False); monkeypatch.delenv("SITE_URL", raising=False)


def links(c):
    """The private link of each pro on the newest job, in the order picked."""
    return [k["token"] for k in c.get("/api/match/admin/jobs", headers=OWNER).get_json()["jobs"][0]["picks"]]


def to(outbox, address):
    return [m for m in outbox if m["to"] == address]


def test_a_new_request_tells_the_customer_the_pros_who_asked_and_the_owner(c, google, on, outbox):
    google()
    cedar, quiet = add_painter(c, "Cedar Lane Builders"), add_painter(c, "Quiet Painters", alerts="none")
    r = request_job(c, [cedar["id"], quiet["id"]], places=["place-brightside-01"])
    assert r.status_code == 201, r.get_json()
    token, (first, second, third) = r.get_json()["token"], links(c)
    # three emails, and no more: nothing to the pro who asked for no alerts, nothing to anyone on Google's list
    assert [(m["to"], m["subject"]) for m in outbox] == [("dana@example.com", "Your request is in"), ("cedar@example.com", "New painting request in East Windsor"),
                                                        ("hello@huequote.test", "Outreach: 1 painter to reach for Dana in East Windsor")]
    mine, pro, owner = outbox
    # the customer: where it stands, the estimate called an estimate, and their own link
    assert "Hi Dana, your request went to the 3 painters you picked." in mine["text"] and "Your AI estimate is $1,195 to $1,290. It is an estimate until a painter confirms it." in mine["text"]
    assert "One of them is not on HueQuote yet. We are reaching out to them for you." in mine["text"] and "Nobody calls you until you choose a painter." in mine["text"]
    assert "%s/status.html#%s" % (SITE, token) in mine["text"] and 'href="%s/status.html#%s"' % (SITE, token) in mine["html"] and "See my request" in mine["html"]
    assert first not in mine["text"] + mine["html"] and "Brightside" not in mine["text"] and "Cedar" not in mine["text"]      # no pro's link, and no name from Google
    # the pro: first name and town, their own link, and nothing else of the customer's
    assert "Hi Cedar, Dana in East Windsor picked Cedar Lane Builders for a price on painting work: one room." in pro["text"] and "The AI estimate is $1,245." in pro["text"]
    assert "%s/job.html#%s" % (SITE, first) in pro["text"] and 'href="%s/job.html#%s"' % (SITE, first) in pro["html"]
    assert "You see their first name and town." in pro["text"] and "To stop them, reply to this email." in pro["text"]
    for hidden in ("555-01", "(609)", "dana@", "08520", token, second, third):
        assert hidden not in pro["text"] + pro["html"], hidden
    # the owner: that there is outreach to do, and where. No phone or email of the customer's.
    assert "Dana in East Windsor (08520) picked 1 painter from Google’s list." in owner["text"] and SITE + "/admin.html" in owner["text"]
    for hidden in ("555-01", "(609)", "dana@", token, third, "Brightside"):
        assert hidden not in owner["text"] + owner["html"], hidden
    # the customer's page knows replies are emailed too
    assert c.get("/api/match/jobs/" + token).get_json()["told"] is True


def test_the_customer_is_told_of_each_reply_and_of_a_changed_one_a_few_times_at_most(c, google, on, outbox):
    google()
    cedar = add_painter(c, "Cedar Lane Builders")
    token = request_job(c, [cedar["id"]], places=["place-brightside-01"]).get_json()["token"]
    first, listed = links(c)
    outbox.clear()
    # one of the owner's pros answers: named, with the price and the note
    assert c.post("/api/match/pick/%s/reply" % first, json={"answer": "counter", "price": 1400, "note": "Can start Monday."}).status_code == 200
    (m,) = outbox
    assert m["to"] == "dana@example.com" and m["subject"] == "A painter replied"
    assert "Hi Dana, Cedar Lane Builders replied: would do it for $1,400." in m["text"] and "Their note: “Can start Monday.”" in m["text"] and "1 of the 2 you picked has replied so far." in m["text"]
    assert "%s/status.html#%s" % (SITE, token) in m["text"] and "Compare and choose" in m["html"] and "The job agreement is between you and the painter you choose." in m["text"]
    assert first not in m["text"] + m["html"] and "555" not in m["text"]
    # a pro from Google's list answers (the owner passed the link on): not named
    assert c.post("/api/match/pick/%s/reply" % listed, json={"answer": "accept"}).status_code == 200
    m = outbox[-1]
    assert len(outbox) == 2 and "Hi Dana, one of the painters you picked replied: will do it at the estimate, $1,245." in m["text"] and "2 of the 2 you picked have replied so far." in m["text"] and "Brightside" not in m["text"]
    # the same answer again, or only the note changed: no email. A new price: one that says it changed.
    assert c.post("/api/match/pick/%s/reply" % first, json={"answer": "counter", "price": 1400, "note": "Can start Monday."}).status_code == 200
    assert c.post("/api/match/pick/%s/reply" % first, json={"answer": "counter", "price": 1400, "note": "Or Tuesday."}).status_code == 200
    assert len(outbox) == 2
    assert c.post("/api/match/pick/%s/reply" % first, json={"answer": "counter", "price": 1350}).status_code == 200
    assert len(outbox) == 3 and outbox[-1]["subject"] == "A painter changed their reply" and "Cedar Lane Builders changed their reply: would do it for $1,350." in outbox[-1]["text"]
    assert c.post("/api/match/pick/%s/reply" % first, json={"answer": "visit"}).status_code == 200
    assert len(outbox) == 4 and "needs to see the job before giving a price" in outbox[-1]["text"]
    # three about one pro is the most: the next change is saved and shows on the page, with no email
    assert c.post("/api/match/pick/%s/reply" % first, json={"answer": "accept"}).status_code == 200
    assert len(outbox) == 4 and c.get("/api/match/jobs/" + token).get_json()["picks"][0]["answer"] == "accept"


def test_the_pro_who_is_chosen_is_told_and_how_to_reach_the_customer_is_not_in_the_email(c, google, on, outbox):
    google()
    cedar, quiet = add_painter(c, "Cedar Lane Builders"), add_painter(c, "Quiet Painters", alerts="none")
    token = request_job(c, [cedar["id"], quiet["id"]]).get_json()["token"]
    first, second = links(c)
    for link in (first, second):
        assert c.post("/api/match/pick/%s/reply" % link, json={"answer": "counter", "price": 1400}).status_code == 200
    picks = c.get("/api/match/jobs/" + token).get_json()["picks"]
    outbox.clear()
    assert c.post("/api/match/jobs/%s/choose" % token, json={"pick": picks[0]["id"]}).status_code == 200
    (m,) = outbox
    assert m["to"] == "cedar@example.com" and m["subject"] == "Dana in East Windsor chose you" and "Hi Cedar, Dana in East Windsor chose Cedar Lane Builders at $1,400." in m["text"]
    assert "%s/job.html#%s" % (SITE, first) in m["text"] and "How to reach them is on your job page now." in m["text"]
    for hidden in ("555-01", "(609)", "dana@", token, second):
        assert hidden not in m["text"] + m["html"], hidden
    # one who asked for no alerts is not told when chosen either
    token = request_job(c, [quiet["id"]]).get_json()["token"]
    assert c.post("/api/match/pick/%s/reply" % links(c)[0], json={"answer": "accept"}).status_code == 200
    outbox.clear()
    assert c.post("/api/match/jobs/%s/choose" % token, json={"pick": c.get("/api/match/jobs/" + token).get_json()["picks"][0]["id"]}).status_code == 200
    assert outbox == []


def test_no_email_given_means_none_to_the_customer(c, google, on, outbox):
    google()
    cedar = add_painter(c, "Cedar Lane Builders")
    token = request_job(c, [cedar["id"]], email="").get_json()["token"]
    assert [m["to"] for m in outbox] == ["cedar@example.com"] and c.get("/api/match/jobs/" + token).get_json()["told"] is False
    assert c.post("/api/match/pick/%s/reply" % links(c)[0], json={"answer": "accept"}).status_code == 200
    assert [m["to"] for m in outbox] == ["cedar@example.com"]


def test_with_no_email_service_nothing_is_sent_and_everything_works(c, google, outbox, monkeypatch):
    monkeypatch.delenv("EMAIL_KEY", raising=False); monkeypatch.delenv("EMAIL_FROM", raising=False)
    google()
    cedar = add_painter(c, "Cedar Lane Builders")
    token = request_job(c, [cedar["id"]], places=["place-brightside-01"]).get_json()["token"]
    assert c.post("/api/match/pick/%s/reply" % links(c)[0], json={"answer": "accept"}).status_code == 200
    st = c.get("/api/match/jobs/" + token).get_json()
    assert c.post("/api/match/jobs/%s/choose" % token, json={"pick": st["picks"][0]["id"]}).status_code == 200
    assert outbox == [] and st["told"] is False


def test_an_email_that_cannot_be_sent_never_gets_in_the_way(c, google, on, monkeypatch):
    google()
    cedar = add_painter(c, "Cedar Lane Builders")
    tried = []

    def down(to, subject, text, html=None):
        tried.append(to)
        raise OSError("the email service is down")
    monkeypatch.setattr(mail, "post", down)
    r = request_job(c, [cedar["id"]])
    assert r.status_code == 201 and tried == ["dana@example.com", "cedar@example.com"]      # each was tried; none stopped the next or the request
    assert c.post("/api/match/pick/%s/reply" % links(c)[0], json={"answer": "accept"}).status_code == 200
    monkeypatch.setattr(mail, "post", lambda to, subject, text, html=None: 500)                # or the service answers that it will not
    token = request_job(c, [cedar["id"]]).get_json()["token"]
    assert c.get("/api/match/jobs/" + token).get_json()["state"] == "open"


def test_one_address_is_told_of_a_few_requests_a_day_and_no_more(c, google, on, outbox):
    google()
    cedar = add_painter(c, "Cedar Lane Builders", alerts="none")
    for n in range(M.MAX_TOLD + 2):
        assert request_job(c, [cedar["id"]]).status_code == 201                                # every request is made
    assert len(to(outbox, "dana@example.com")) == M.MAX_TOLD
    assert request_job(c, [cedar["id"]], email="someone.else@example.com").status_code == 201 and len(to(outbox, "someone.else@example.com")) == 1


def test_where_the_owner_is_told_can_be_moved_or_turned_off(c, google, on, outbox, monkeypatch):
    google()
    monkeypatch.setenv("OWNER_EMAIL", "owner@example.net")
    assert request_job(c, [], places=["place-brightside-01", "place-cedarlane-003"]).status_code == 201
    (m,) = to(outbox, "owner@example.net")
    assert m["subject"] == "Outreach: 2 painters to reach for Dana in East Windsor" and to(outbox, "hello@huequote.test") == []
    assert "They are not on HueQuote yet. We are reaching out to them for you." in to(outbox, "dana@example.com")[0]["text"]
    outbox.clear(); monkeypatch.setenv("OWNER_EMAIL", "off")
    assert request_job(c, [], places=["place-brightside-01"]).status_code == 201
    assert [m["to"] for m in outbox] == ["dana@example.com"] and "That painter is not on HueQuote yet." in outbox[0]["text"]


def test_what_people_typed_cannot_break_out_of_the_email():
    m = N.replied("<b>Dana</b>", "TOK", 'Cedar & "Sons" <script>', "counter", 1400, "</p><a href='http://x.example'>click</a>", 1, 2, "painter", "painters", False)
    assert "<b>" not in m["html"] and "<script>" not in m["html"] and "href='http://x.example'" not in m["html"] and "&lt;b&gt;Dana&lt;/b&gt;" in m["html"]
    assert m["html"].count("<a ") == 1 and 'href="https://huequote.com/status.html#TOK"' in m["html"]      # the one link is the app's own
    m = N.new_job("Cedar", "Cedar Lane Builders", "PICK", "Dana", "East Windsor", "general", ["Kitchen", "Den"], 3385, "Jan 28")
    assert m["subject"] == "New paint and flooring request in East Windsor" and "a project of 2 rooms" in m["text"]
    assert N.new_job("Cedar", "Cedar Floors", "PICK", "Dana", "Hightstown", "flooring", [], 2140, "Jan 28")["subject"] == "New flooring request in Hightstown"


def test_the_address_the_site_lives_at_can_be_set(monkeypatch):
    monkeypatch.setenv("SITE_URL", "https://example.org/app/")
    assert "https://example.org/app/status.html#TOK" in N.request_in("Dana", "TOK", 1, "painter", "painters", [], 1195, 1290, "Jan 28", 0)["text"]


def test_sending_waits_for_nothing_and_logs_no_address(on, monkeypatch, caplog):
    """In the background, as on the live server: the call comes back at once, and what is logged of a failure has no address or words in it."""
    import threading
    gate, done = threading.Event(), threading.Event()

    def slow(to, subject, text, html=None):
        gate.wait(5); done.set()
        return 503
    monkeypatch.setattr(mail, "post", slow); monkeypatch.setattr(mail, "background", True)
    with caplog.at_level("WARNING", logger="huequote.mail"):
        mail.send_all([{"to": "dana@example.com", "subject": "Your request is in", "text": "Hi Dana", "html": "<p>Hi Dana</p>"}, None, {"to": "", "subject": "x", "text": "y"}])
        assert not done.is_set()                                          # it did not wait for the service
        gate.set(); assert done.wait(5)
        for _ in range(50):
            if caplog.records: break
            threading.Event().wait(0.05)
    assert [r.getMessage() for r in caplog.records] == ["a notice was not sent: the email service answered 503"]
    assert "dana" not in caplog.text and "Hi Dana" not in caplog.text


def test_an_email_goes_to_the_service_in_the_shape_it_asks_for(on, monkeypatch):
    from conftest import REAL_POST
    seen = {}

    class Taken:
        status_code = 200
    monkeypatch.setattr(mail.requests, "post", lambda url, **kw: (seen.update(url=url, **kw), Taken())[1])
    assert REAL_POST("dana@example.com", "Your request is in", "Hi Dana", "<p>Hi Dana</p>") == 200
    assert seen == {"url": "https://api.resend.com/emails", "headers": {"Authorization": "Bearer re_test_key"}, "timeout": 10,
                    "json": {"from": "HueQuote <hello@huequote.test>", "to": ["dana@example.com"], "subject": "Your request is in", "text": "Hi Dana", "html": "<p>Hi Dana</p>"}}


def test_a_database_from_before_notices_gains_its_column(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(tmp_path / "v52.db")); monkeypatch.setenv("ADMIN_PASSWORD", "owner-password-123"); monkeypatch.setenv("BETA_ACCESS_TOKEN", "t" * 32)
    monkeypatch.setenv("EMAIL_KEY", "re_test_key"); monkeypatch.setenv("EMAIL_FROM", "HueQuote <hello@huequote.test>")
    M._engine = None
    try:
        c = A.app.test_client()
        cedar = add_painter(c, "Cedar Lane Builders")
        token = request_job(c, [cedar["id"]]).get_json()["token"]
        with M.engine().begin() as conn:                                  # as V52 left the table
            conn.execute(sa.text("ALTER TABLE picks DROP COLUMN mailed"))
        M._engine = None                                                  # the server starts again, on V53
        assert "mailed" in {col["name"] for col in sa.inspect(M.engine()).get_columns("picks")}
        assert c.post("/api/match/pick/%s/reply" % links(c)[0], json={"answer": "accept"}).status_code == 200
        assert c.get("/api/match/jobs/" + token).get_json()["picks"][0]["answer"] == "accept"
    finally:
        M._engine = None
