"""Checks for the room scan, with a stand-in vision model."""
import base64, io, os, sys
import numpy as np
import pytest
from PIL import Image

os.environ.setdefault("BETA_ACCESS_TOKEN", "t" * 32)
os.environ.setdefault("OPENAI_API_KEY", "test")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ai_beta import app as A
from ai_beta import scan as S
import fake_providers as F

CODE = {"Authorization": "Bearer " + os.environ["BETA_ACCESS_TOKEN"]}
GOOD = {"length_ft": 11.8, "width_ft": 14.2, "ceiling_ft": 8, "size_confidence": "medium", "size_basis": "door height", "doors": 2, "windows": 3, "closets": 1,
        "shape": "rectangular", "angled_walls": False, "ceiling_type": "tray", "ceiling_texture": "smooth", "wall_tone": "dark", "crown_molding": True,
        "issues": [{"kind": "hole", "where": "left wall near the window", "size": "small", "count": 2, "photo": 1}, {"kind": "crack", "where": "above the door", "size": "medium", "count": 1, "photo": 2}],
        "notes": "Heavy dresser on the back wall."}


def photo(size=(1600, 1200)):
    out = io.BytesIO()
    Image.fromarray(np.full(size[::-1] + (3,), (180, 175, 160), np.uint8)).save(out, "JPEG", quality=80)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()


@pytest.fixture
def c(monkeypatch):
    monkeypatch.setenv("BETA_ACCESS_TOKEN", "t" * 32)
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setenv("BETA_DAILY_CALLS", "500")
    A.COUNTER.update(day="", calls=0)
    F.CALLS.clear()
    return A.app.test_client()


def ask(c, photos=None, **over):
    return c.post("/api/scan", json={"photos": photos if photos is not None else [photo(), photo()], "consent": True, **over}, headers=CODE)


def test_scan_sizes_the_room_and_lists_what_it_saw(c, monkeypatch):
    monkeypatch.setattr(S.requests, "post", F.make({}, scan=GOOD))
    r = ask(c)
    assert r.status_code == 200, r.get_json()
    s = r.get_json()["scan"]
    assert (s["length_ft"], s["width_ft"], s["ceiling_ft"]) == (14.0, 12.0, 8.0)            # rounded to half feet, longer side first
    assert (s["doors"], s["windows"], s["closets"], s["size_confidence"]) == (2, 3, 1, "medium")
    assert s["ceiling_type"] == "tray" and s["wall_tone"] == "dark" and s["crown_molding"] is True
    assert [(i["kind"], i["size"], i["count"], i["photo"]) for i in s["issues"]] == [("hole", "small", 2, 1), ("crack", "medium", 1, 2)]
    sent = [body for url, body in F.CALLS if url.endswith("/v1/responses")]
    assert len(sent) == 1 and sent[0]["model"] == "gpt-6.3-astra" and sent[0]["text"]["format"]["type"] == "json_schema" and sent[0]["store"] is False
    assert sum(1 for part in sent[0]["input"][0]["content"] if part["type"] == "input_image") == 2      # one call, all photos together
    assert A.COUNTER["calls"] == S.COST


def test_what_the_model_says_is_not_trusted(c, monkeypatch):
    wild = {**GOOD, "length_ft": 900, "width_ft": -3, "ceiling_ft": 2, "doors": 99, "windows": -4, "shape": "castle", "size_confidence": "certain", "wall_tone": "plaid",
            "size_basis": "<script>alert(1)</script> " + "x" * 300, "notes": "line one\nline two {{x}}",
            "issues": [{"kind": "hole", "where": "<b>wall</b>" + "y" * 200, "size": "huge", "count": 500, "photo": 9}, {"kind": "ghost", "where": "attic", "size": "small", "count": 1, "photo": 1}, "nonsense"] + [GOOD["issues"][0]] * 20}
    monkeypatch.setattr(S.requests, "post", F.make({}, scan=wild))
    s = ask(c).get_json()["scan"]
    assert (s["length_ft"], s["width_ft"], s["ceiling_ft"], s["doors"], s["windows"]) == (60.0, 5.0, 6.0, 8, 0)
    assert (s["shape"], s["size_confidence"], s["wall_tone"]) == ("rectangular", "low", "medium")
    assert "<" not in s["size_basis"] and len(s["size_basis"]) <= 80 and "{" not in s["notes"] and "\n" not in s["notes"]
    assert len(s["issues"]) <= 8 and s["issues"][0] == {"kind": "hole", "where": "bwall/b" + "y" * 53, "size": "small", "count": 20, "photo": 2}
    assert all(i["kind"] != "ghost" for i in s["issues"])


def test_scan_guards(c, monkeypatch):
    monkeypatch.setattr(S.requests, "post", F.make({}, scan=GOOD))
    assert c.post("/api/scan", json={"photos": [photo()], "consent": True}).status_code == 401
    assert ask(c, consent=False).status_code == 422                                           # photos go nowhere without a yes
    assert ask(c, photos=[]).status_code == 422 and ask(c, photos=[photo()] * 5).status_code == 422
    assert ask(c, photos=["data:image/png;base64,AAAA"]).status_code == 422
    assert not F.CALLS and A.COUNTER["calls"] == 0
    monkeypatch.setenv("BETA_DAILY_CALLS", "5")
    assert ask(c).status_code == 429 and not F.CALLS                                          # over budget: no call is made


def test_scan_fails_politely(c, monkeypatch):
    monkeypatch.setattr(S.requests, "post", F.make({}, scan="I cannot help with that."))
    r = ask(c)
    assert r.status_code == 502 and r.get_json()["error"] == "The room scan could not read these photos"
    monkeypatch.setattr(S.requests, "post", F.make({}, scan={"length_ft": "big"}))
    assert ask(c).status_code == 502


def test_scan_falls_back_when_the_first_model_is_not_available(c, monkeypatch):
    monkeypatch.setattr(S.requests, "post", F.make({}, scan=GOOD, scan_refuses=("gpt-6.3-astra",)))
    r = ask(c)
    assert r.status_code == 200 and r.get_json()["model"] == "gpt-6-astra"
    assert [body["model"] for url, body in F.CALLS] == ["gpt-6.3-astra", "gpt-6-astra"]


def test_photos_are_shrunk_before_they_are_sent():
    with Image.open(io.BytesIO(base64.b64decode(S.read_photo(photo((2400, 1800))).split(",", 1)[1]))) as im:
        assert max(im.size) == 1024
