"""Checks for a business account's own rates (V54): what is kept, who may read it, and what is refused."""
import json
import sqlalchemy as sa
from test_project_request import c, sign_in, CODE                    # noqa: F401 (c is the fixture)
from ai_beta import app as A
from ai_beta import accounts as AC
from ai_beta import match as M


def me(c, who):
    return c.get("/api/account/me", headers=who).get_json()["user"]


def test_a_business_account_keeps_its_own_rates(c):
    dana, eve = sign_in(c, "dana@example.com"), sign_in(c, "eve@example.com")
    assert me(c, dana)["kind"] == "home" and me(c, dana)["rates"] is None                     # none until they are set
    assert c.post("/api/account/me", json={"kind": "pro"}, headers=dana).get_json()["user"]["kind"] == "pro"
    r = c.post("/api/account/me", json={"rates": {"wall": 1.5, "ceil": 1.1, "minimum": 900, "wood": 12, "stairWood": 180.456}}, headers=dana)
    assert r.status_code == 200 and r.get_json()["user"]["rates"] == {"wall": 1.5, "ceil": 1.1, "minimum": 900.0, "wood": 12.0, "stairWood": 180.46}      # to the cent
    assert me(c, dana)["rates"]["wall"] == 1.5 and me(c, dana)["kind"] == "pro"
    # signing in again gives them back; they are this account's alone
    again = c.post("/api/account/google", json={"credential": "dana@example.com"}).get_json()
    assert again["user"]["rates"]["minimum"] == 900 and me(c, eve)["rates"] is None and "1.5" not in json.dumps(me(c, eve))
    # a later save replaces the set; a name that is not a rate is dropped; changing the name or kind leaves them alone
    r = c.post("/api/account/me", json={"rates": {"wall": 2, "bonus": 5, "__proto__": 1}}, headers=dana)
    assert r.get_json()["user"]["rates"] == {"wall": 2.0}
    assert c.post("/api/account/me", json={"name": "Dana P"}, headers=dana).get_json()["user"]["rates"] == {"wall": 2.0}
    assert c.post("/api/account/me", json={"kind": "home"}, headers=dana).get_json()["user"]["rates"] == {"wall": 2.0}      # kept, should the account be a business again
    # none puts the standard numbers back
    assert c.post("/api/account/me", json={"rates": None}, headers=dana).get_json()["user"]["rates"] is None


def test_rates_that_are_not_plain_amounts_are_refused_and_nothing_changes(c):
    dana = sign_in(c, "dana@example.com")
    assert c.post("/api/account/me", json={"rates": {"wall": 1.5}}, headers=dana).status_code == 200
    for bad in ({"wall": -1}, {"wall": "1.5"}, {"wall": True}, {"wall": None}, {"wall": 100001}, {"wall": [1]}, "1.5", [1.5], 7):
        r = c.post("/api/account/me", json={"rates": bad, "name": "Changed"}, headers=dana)
        assert r.status_code == 422 and r.get_json()["error"] in ("Each rate is a number of dollars, zero or more", "Those rates could not be read"), (bad, r.get_json())
    r = c.post("/api/account/me", data='{"rates": {"wall": NaN}}', content_type="application/json", headers=dana)      # not a number at all
    assert r.status_code == 422
    assert me(c, dana)["rates"] == {"wall": 1.5} and me(c, dana)["name"] != "Changed"
    assert c.post("/api/account/me", json={"rates": {"wall": 0, "minimum": 100000}}, headers=dana).get_json()["user"]["rates"] == {"wall": 0.0, "minimum": 100000.0}      # zero and the most are fine
    assert c.post("/api/account/me", json={"rates": {"wall": 2}}).status_code == 401                                   # signed in, or nothing


def test_every_rate_the_page_knows_can_be_kept():
    assert len(AC.RATE_KEYS) == len(set(AC.RATE_KEYS)) == 26


def test_a_database_from_before_rates_gains_its_column_and_keeps_its_accounts(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(tmp_path / "v53.db")); monkeypatch.setenv("ADMIN_PASSWORD", "owner-password-123"); monkeypatch.setenv("BETA_ACCESS_TOKEN", "t" * 32)
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "1234-test.apps.googleusercontent.com")
    import time
    monkeypatch.setattr(AC, "google_claims", lambda cred: {"aud": "1234-test.apps.googleusercontent.com", "iss": "https://accounts.google.com", "exp": str(int(time.time()) + 600), "email": cred, "email_verified": "true", "sub": "g-" + cred})
    M._engine = None
    try:
        c = A.app.test_client()
        who = {"X-Account": c.post("/api/account/google", json={"credential": "dana@example.com", "kind": "pro"}).get_json()["session"]}
        with M.engine().begin() as conn:                                  # as V53 left the table
            conn.execute(sa.text("ALTER TABLE users DROP COLUMN rates"))
        M._engine = None                                                  # the server starts again, on V54
        assert "rates" in {col["name"] for col in sa.inspect(M.engine()).get_columns("users")}
        u = c.get("/api/account/me", headers=who).get_json()["user"]
        assert u["kind"] == "pro" and u["rates"] is None
        assert c.post("/api/account/me", json={"rates": {"wall": 1.5}}, headers=who).get_json()["user"]["rates"] == {"wall": 1.5}
    finally:
        M._engine = None
