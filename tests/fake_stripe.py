"""A stand-in for Stripe's payment pages, so that buying can be checked with no key, no card and no network.

It answers the three requests pay.py makes (open a payment page, read it, close it) in Stripe's own shapes, and a
test can say what the buyer did: pay(id) or nothing. It keeps every request it was sent in `calls`.
"""
import secrets


class Reply:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        if self._body is None:
            raise ValueError("not JSON")
        return self._body


class RequestException(Exception):
    pass


class Stripe:
    RequestException = RequestException

    def __init__(self, page="https://checkout.stripe.com/c/pay/"):
        self.page, self.sessions, self.calls = page, {}, []
        self.down = False          # the network is gone
        self.live = False          # it answers as a live account would
        self.broken = None         # a status it answers every request with

    def request(self, method, url, auth=None, data=None, timeout=None):
        data = dict(data or {})
        self.calls.append({"method": method, "url": url, "auth": auth, "data": data, "timeout": timeout})
        if self.down:
            raise RequestException("no network")
        if self.broken:
            return Reply(self.broken, None if self.broken == 502 else {"error": {"type": "api_error"}})
        assert url.startswith("https://api.stripe.com/v1/"), url
        if not auth or not str(auth[0]).startswith(("sk_test_", "rk_test_")) or auth[1] != "":
            return Reply(401, {"error": {"type": "invalid_request_error"}})
        path = url[len("https://api.stripe.com"):]
        if method == "POST" and path == "/v1/checkout/sessions":
            sid = "cs_test_" + secrets.token_hex(24)
            s = {"id": sid, "object": "checkout.session", "livemode": self.live, "mode": data["mode"], "status": "open", "payment_status": "unpaid",
                 "amount_total": int(data["line_items[0][price_data][unit_amount]"]) * int(data["line_items[0][quantity]"]),
                 "currency": data["line_items[0][price_data][currency]"], "client_reference_id": data.get("client_reference_id"),
                 "success_url": data["success_url"], "cancel_url": data.get("cancel_url"), "url": self.page + sid,
                 "metadata": {k[9:-1]: v for k, v in data.items() if k.startswith("metadata[")}, "customer_email": data.get("customer_email")}
            self.sessions[sid] = s
            return Reply(200, dict(s))
        parts = path.split("/")
        s = self.sessions.get(parts[4]) if len(parts) > 4 and parts[:4] == ["", "v1", "checkout", "sessions"] else None
        if s is None:
            return Reply(404, {"error": {"type": "invalid_request_error", "code": "resource_missing"}})
        if method == "GET" and len(parts) == 5:
            return Reply(200, dict(s))
        if method == "POST" and parts[5:] == ["expire"]:
            if s["status"] != "open":
                return Reply(400, {"error": {"type": "invalid_request_error"}})
            s.update(status="expired", url=None)
            return Reply(200, dict(s))
        return Reply(404, {"error": {"type": "invalid_request_error"}})

    # what the buyer does on the payment page
    def pay(self, sid):
        assert self.sessions[sid]["status"] == "open", "that payment page is closed"
        self.sessions[sid].update(status="complete", payment_status="paid", url=None)

    def last(self):
        return list(self.sessions)[-1]
