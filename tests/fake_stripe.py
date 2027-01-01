"""A stand-in for Stripe, so that buying can be checked with no key, no card and no network.

It answers the requests pay.py makes in Stripe's own shapes: a payment page (open one, read it, close it), a plan
(read it, cancel it) and the page for managing a plan (open one). A test says what the buyer or Stripe did: pay(id),
renew(plan), fail(plan), recover(plan), cancel_later(plan), end(plan), forget(plan). Every request it was sent is kept
in `calls`.
"""
import secrets, time

MONTH = 30 * 24 * 3600


class Reply:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        if self._body is None:
            raise ValueError("not JSON")
        return self._body


class RequestException(Exception):
    pass


def no(status=400, code="", message=""):
    return Reply(status, {"error": {"type": "invalid_request_error", "code": code, "message": message}})


class Stripe:
    RequestException = RequestException

    def __init__(self, page="https://checkout.stripe.com/c/pay/", portal="https://billing.stripe.com/p/session/"):
        self.page, self.portal, self.sessions, self.subs, self.portals, self.calls = page, portal, {}, {}, {}, []
        self.down = False          # the network is gone
        self.live = False          # it answers as a live account would
        self.broken = None         # a status it answers every request with
        self.portal_ready = True   # the page for managing a plan has been set up in the dashboard

    def request(self, method, url, auth=None, data=None, timeout=None):
        data = dict(data or {})
        self.calls.append({"method": method, "url": url, "auth": auth, "data": data, "timeout": timeout})
        if self.down:
            raise RequestException("no network")
        if self.broken:
            return Reply(self.broken, None if self.broken == 502 else {"error": {"type": "api_error"}})
        assert url.startswith("https://api.stripe.com/v1/"), url
        if not auth or not str(auth[0]).startswith(("sk_test_", "rk_test_")) or auth[1] != "":
            return no(401)
        parts = url[len("https://api.stripe.com/v1/"):].split("/")
        if parts[:2] == ["checkout", "sessions"]:
            return self.checkout(method, parts[2:], data)
        if parts[0] == "subscriptions" and len(parts) == 2:
            s = self.subs.get(parts[1])
            if s is None:
                return no(404, "resource_missing", "No such subscription")
            if method == "GET":
                return Reply(200, dict(s))
            if method == "DELETE":
                if s["status"] == "canceled":
                    return no(400, "", "This subscription is already canceled")
                s.update(status="canceled", canceled_at=int(time.time()), ended_at=int(time.time()))
                return Reply(200, dict(s))
        if parts == ["billing_portal", "sessions"] and method == "POST":
            if not self.portal_ready:
                return no(400, "", "No configuration provided and your test mode default configuration has not been created.")
            if not any(s["customer"] == data.get("customer") for s in self.subs.values()):
                return no(400, "resource_missing", "No such customer")
            pid = "bps_" + secrets.token_hex(12)
            self.portals[pid] = {"id": pid, "object": "billing_portal.session", "customer": data["customer"], "return_url": data.get("return_url"), "livemode": self.live, "url": self.portal + pid}
            return Reply(200, dict(self.portals[pid]))
        return no(404)

    def checkout(self, method, rest, data):
        if method == "POST" and not rest:
            sid = "cs_test_" + secrets.token_hex(24)
            s = {"id": sid, "object": "checkout.session", "livemode": self.live, "mode": data["mode"], "status": "open", "payment_status": "unpaid",
                 "amount_total": int(data["line_items[0][price_data][unit_amount]"]) * int(data["line_items[0][quantity]"]),
                 "currency": data["line_items[0][price_data][currency]"], "client_reference_id": data.get("client_reference_id"),
                 "success_url": data["success_url"], "cancel_url": data.get("cancel_url"), "url": self.page + sid, "subscription": None, "customer": None,
                 "metadata": {k[9:-1]: v for k, v in data.items() if k.startswith("metadata[")}, "customer_email": data.get("customer_email"),
                 "_every": data.get("line_items[0][price_data][recurring][interval]"), "_plan_metadata": {k[28:-1]: v for k, v in data.items() if k.startswith("subscription_data[metadata][")}}
            if (s["mode"] == "subscription") != bool(s["_every"]):
                return no(400, "", "subscription mode needs a recurring price, and only it")
            self.sessions[sid] = s
            return Reply(200, {k: v for k, v in s.items() if not k.startswith("_")})
        s = self.sessions.get(rest[0]) if rest else None
        if s is None:
            return no(404, "resource_missing")
        if method == "GET" and len(rest) == 1:
            return Reply(200, {k: v for k, v in s.items() if not k.startswith("_")})
        if method == "POST" and rest[1:] == ["expire"]:
            if s["status"] != "open":
                return no(400)
            s.update(status="expired", url=None)
            return Reply(200, {k: v for k, v in s.items() if not k.startswith("_")})
        return no(404)

    # what the buyer does on the payment page
    def pay(self, sid, at=None):
        s = self.sessions[sid]
        assert s["status"] == "open", "that payment page is closed"
        s.update(status="complete", payment_status="paid", url=None)
        if s["mode"] == "subscription":      # the first month is paid: the plan starts
            sub, who, t = "sub_" + secrets.token_hex(12), "cus_" + secrets.token_hex(8), int(at or time.time())
            self.subs[sub] = {"id": sub, "object": "subscription", "livemode": self.live, "status": "active", "customer": who, "cancel_at_period_end": False, "cancel_at": None,
                              "canceled_at": None, "ended_at": None, "metadata": dict(s["_plan_metadata"]), "latest_invoice": "in_" + secrets.token_hex(8),
                              "items": {"object": "list", "data": [{"id": "si_" + secrets.token_hex(6), "current_period_start": t, "current_period_end": t + MONTH, "quantity": 1,
                                                                    "price": {"unit_amount": s["amount_total"], "currency": s["currency"], "type": "recurring",
                                                                              "recurring": {"interval": s["_every"], "interval_count": 1}}}]}}
            s.update(subscription=sub, customer=who)
            return sub

    def last(self):
        return list(self.sessions)[-1]

    # what happens to a plan at Stripe
    def item(self, sub):
        return self.subs[sub]["items"]["data"][0]

    def renew(self, sub):          # the next month begins (and is paid, unless fail() follows)
        i = self.item(sub); i.update(current_period_start=i["current_period_end"], current_period_end=i["current_period_end"] + MONTH)

    def fail(self, sub):           # the payment did not go through
        self.subs[sub]["status"] = "past_due"

    def recover(self, sub):        # and then it did
        self.subs[sub]["status"] = "active"

    def cancel_later(self, sub, on=True):      # the buyer cancels on Stripe's page: it runs to the end of the paid month
        self.subs[sub]["cancel_at_period_end"] = on

    def end(self, sub):            # the paid month is over, or Stripe gave up collecting
        self.subs[sub].update(status="canceled", ended_at=int(time.time()))

    def forget(self, sub):         # Stripe no longer has it
        del self.subs[sub]
