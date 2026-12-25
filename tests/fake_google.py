"""A stand-in for Google's Places API (New), for tests and local runs. It never calls Google.

It answers the two calls the app makes (Text Search and Place Details), returns only the
fields the request's field mask asks for, and keeps a record of every call."""
from fake_providers import Reply

SEARCH = "https://places.googleapis.com/v1/places:searchText"
DETAILS = "https://places.googleapis.com/v1/places/"
HOME = (40.2590, -74.5240)                     # the middle of the test zip


def listing(pid, name, rating, reviews, at=HOME, types=("painter", "point_of_interest", "establishment"), status="OPERATIONAL", phone="(609) 555-0100", credit=None, shown=None):
    p = {"id": pid, "displayName": {"text": name, "languageCode": "en"}, "rating": rating, "userRatingCount": reviews, "types": list(types), "primaryType": types[0] if types else None,
         "businessStatus": status, "googleMapsUri": "https://maps.google.com/?cid=" + str(abs(hash(pid)) % 10**12), "nationalPhoneNumber": phone,
         "attributions": [{"provider": credit, "providerUri": "https://example.com"}] if credit else []}
    if at:
        p["location"] = {"latitude": at[0], "longitude": at[1]}
    if shown:                                  # the category words Google shows for the business
        p["primaryTypeDisplayName"] = {"text": shown, "languageCode": "en"}
    return p


class Google:
    def __init__(self, listings=(), zips=None, error=None, refuse_option=None):
        self.listings = list(listings)
        self.zips = {"08520": HOME, "08999": HOME} if zips is None else zips
        self.error = error                       # (status, body): answer every call with this
        self.refuse_option = refuse_option       # a request option to reject with a 400, as Google does for ones it does not take
        self.calls = []

    @staticmethod
    def _only(place, mask, prefix):
        want = {f[len(prefix):] for f in mask.split(",") if f.startswith(prefix)}
        return {k: v for k, v in place.items() if k in want}

    def post(self, url, headers=None, json=None, timeout=None, **kw):
        assert url == SEARCH, url
        mask = headers["X-Goog-FieldMask"]
        assert " " not in mask and headers["X-Goog-Api-Key"]
        self.calls.append(("search", dict(json), mask))
        if self.error:
            return Reply(*self.error)
        if self.refuse_option and self.refuse_option in json:
            return Reply(400, {"error": {"code": 400, "status": "INVALID_ARGUMENT", "message": "Unknown name \"" + self.refuse_option + "\""}})
        if json["textQuery"].endswith(", USA"):                          # a zip code on its own
            at = self.zips.get(json["textQuery"].split(",")[0])
            found = [{"id": "zip-" + json["textQuery"][:5] + "-000000", "types": ["postal_code"], "location": {"latitude": at[0], "longitude": at[1]}}] if at else []
            return Reply(200, {"places": [self._only(p, mask, "places.") for p in found]} if found else {})
        assert json["pageSize"] <= 20 and json.get("locationBias", {"circle": {"radius": 0}})["circle"]["radius"] <= 50000
        return Reply(200, {"places": [self._only(p, mask, "places.") for p in self.listings[:json["pageSize"]]]})

    def get(self, url, headers=None, timeout=None, **kw):
        assert url.startswith(DETAILS), url
        mask, pid = headers["X-Goog-FieldMask"], url[len(DETAILS):]
        self.calls.append(("details", pid, mask))
        if self.error:
            return Reply(*self.error)
        place = next((p for p in self.listings if p["id"] == pid), None)
        if not place:
            return Reply(404, {"error": {"code": 404, "status": "NOT_FOUND", "message": "Place ID is no longer valid."}})
        return Reply(200, self._only(place, ",".join("x." + f for f in mask.split(",")), "x."))

    def count(self, kind):
        return sum(1 for c in self.calls if c[0] == kind)
