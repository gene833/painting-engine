"""The sample room: one room the owner saves for visitors to try at the door, with no code and no AI."""
import base64, io

import pytest
from PIL import Image

from test_match import CODE, OWNER, c   # noqa: F401  (c is the test client with a fresh database)


def uri(im, kind="PNG"):
    out = io.BytesIO(); im.save(out, kind)
    return "data:image/%s;base64,%s" % (kind.lower(), base64.b64encode(out.getvalue()).decode())


def picture(uri_text):
    return Image.open(io.BytesIO(base64.b64decode(uri_text.split(",", 1)[1])))


def outline(w=160, h=120):
    """An outline as the server sends it: the surface number in red, how sure in green."""
    return Image.frombytes("RGB", (w, h), bytes(v for y in range(h) for x in range(w) for v in ((x * 9 // w) + 1, (y * 255) // h, 0)))


def room(**over):
    seg = {"photo": uri(Image.new("RGB", (160, 120), (180, 170, 150)), "JPEG"), "mask": uri(outline()), "mask_format": 2, "floor": uri(Image.new("L", (160, 120), 1)),
           "object_map": uri(Image.new("RGB", (160, 120), (3, 0, 0))), "labels": "not kept", "quality": {"not": "kept"},
           "objects": [{"id": 3, "kind": "furniture"}, {"id": 4, "kind": "wall_art"}, {"id": 0, "kind": "furniture"}, {"id": 5, "kind": "<b>"}, {"id": True, "kind": "blinds"}, "junk"]}
    body = {"name": "  Living   room ", "seg": seg, "empty": {"photo": seg["photo"], "mask": seg["mask"], "mask_format": 2, "floor": None},
            "scan": {"length_ft": 14, "width_ft": 12, "ceiling_ft": 8, "doors": 1, "windows": 2, "size_confidence": "high", "wall_tone": "light", "notes": "not kept", "issues": [1]}}
    body.update(over)
    return body


def test_there_is_no_sample_room_until_the_owner_saves_one(c):
    assert c.get("/api/match/sample").status_code == 404 and c.get("/api/match/sample?peek=1").status_code == 404
    assert c.post("/api/match/admin/sample", json=room()).status_code == 401                       # only the owner saves one
    assert c.post("/api/match/admin/sample", json=room(), headers=CODE).status_code == 401         # the access code is not the owner password
    assert c.get("/api/match/sample").status_code == 404


def test_the_owner_saves_a_room_and_anyone_can_open_it_without_a_code(c):
    r = c.post("/api/match/admin/sample", json=room(), headers=OWNER)
    assert r.status_code == 201 and r.get_json()["name"] == "Living room"
    assert c.get("/api/match/sample?peek=1").get_json() == {"name": "Living room"}                 # the door only asks whether there is one
    d = c.get("/api/match/sample").get_json()                                                      # no access code
    assert set(d) == {"name", "photo", "mask", "mask_format", "floor", "object_map", "objects", "empty", "scan"}      # only what the page reads
    assert d["photo"].startswith("data:image/jpeg;base64,") and picture(d["photo"]).size == (160, 120)
    assert d["mask"].startswith("data:image/png;base64,") and picture(d["mask"]).convert("RGB").tobytes() == outline().tobytes()      # an outline keeps every value exactly
    assert d["mask_format"] == 2 and picture(d["floor"]).size == (160, 120) and picture(d["object_map"]).getpixel((5, 5))[0] == 3
    assert d["objects"] == [{"id": 3, "kind": "furniture"}, {"id": 4, "kind": "wall_art"}]
    assert d["empty"]["floor"] is None and d["empty"]["mask_format"] == 2 and d["empty"]["photo"].startswith("data:image/jpeg;base64,")
    assert d["scan"] == {"length_ft": 14, "width_ft": 12, "ceiling_ft": 8, "doors": 1, "windows": 2, "size_confidence": "high", "wall_tone": "light"}


def test_a_new_sample_replaces_the_old_one_and_the_owner_can_remove_it(c):
    assert c.post("/api/match/admin/sample", json=room(), headers=OWNER).status_code == 201
    # saved again without the emptied picture, a size, or a name
    assert c.post("/api/match/admin/sample", json=room(name="", empty=None, scan={"length_ft": 900, "width_ft": 12, "ceiling_ft": 8, "doors": 1, "windows": 2}), headers=OWNER).status_code == 201
    d = c.get("/api/match/sample").get_json()
    assert d["name"] == "Sample room" and d["empty"] is None and d["scan"] is None                 # a size that cannot be right is not kept at all
    assert c.post("/api/match/admin/sample", json={"remove": True}).status_code == 401
    assert c.post("/api/match/admin/sample", json={"remove": True}, headers=OWNER).status_code == 200
    assert c.get("/api/match/sample").status_code == 404 and c.get("/api/match/sample?peek=1").status_code == 404


@pytest.mark.parametrize("change", [
    lambda b: b.update(seg=None),
    lambda b: b["seg"].update(photo="data:text/html;base64," + base64.b64encode(b"<script>alert(1)</script>").decode()),
    lambda b: b["seg"].update(mask="data:image/png;base64," + base64.b64encode(b"not a picture").decode()),
    lambda b: b["seg"].update(mask="data:image/svg+xml;base64," + base64.b64encode(b"<svg xmlns='http://www.w3.org/2000/svg'/>").decode()),
    lambda b: b["seg"].update(object_map=None),
    lambda b: b["seg"].update(photo=uri(Image.new("RGB", (3000, 200)), "JPEG")),
    lambda b: b["seg"].update(mask=uri(Image.new("RGB", (20, 20)))),
    lambda b: b.update(empty={"photo": "x", "mask": "y"}),
])
def test_a_sample_that_is_not_pictures_is_refused_and_the_old_one_stays(c, change):
    assert c.post("/api/match/admin/sample", json=room(), headers=OWNER).status_code == 201
    body = room(name="Bad")
    change(body)
    assert c.post("/api/match/admin/sample", json=body, headers=OWNER).status_code == 422
    assert c.get("/api/match/sample?peek=1").get_json() == {"name": "Living room"}
