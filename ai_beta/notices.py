"""The words of the notices about a request (V53). Each function answers a subject, a plain-text body and the same
as a small HTML page in the app's look. Nothing here reads the database or sends anything.

What a notice may say follows the rules of the request itself: a pro is told the customer's first name and town and
nothing else; no phone number, email address or street address is in any notice; a price from the app is called
an estimate; and a pro from Google's list is never named (only the place ID is kept, and nobody on that list is
written to)."""
import html as _html
import os


def site():
    return (os.getenv("SITE_URL", "").strip() or "https://huequote.com").rstrip("/")


def money(n):
    return "$" + format(int(round(n)), ",")


def count(n, one, many):
    return "1 " + one if n == 1 else "%d %s" % (n, many)


def _page(heading, paragraphs, button, link, small, foot):
    """The two bodies. `paragraphs` and `small` are lists of plain sentences; every word is escaped for the HTML."""
    e = _html.escape
    text = "\n\n".join([heading] + paragraphs + ["%s:\n%s" % (button, link)] + small + ["HueQuote", foot])
    p = "".join('<p style="margin:0 0 12px;font-size:16px;line-height:1.5;color:#151411">%s</p>' % e(s) for s in paragraphs)
    s = "".join('<p style="margin:0 0 8px;font-size:14px;line-height:1.5;color:#55554F">%s</p>' % e(x) for x in small)
    page = (
        '<div style="margin:0;padding:32px 16px;background:#FAFAF9;font-family:-apple-system,BlinkMacSystemFont,\'Segoe UI\',Roboto,Helvetica,Arial,sans-serif;color:#151411">'
        '<div style="max-width:520px;margin:0 auto">'
        '<div style="margin:0 4px 18px;font-size:18px;font-weight:600;letter-spacing:-0.01em;color:#151411">HueQuote</div>'
        '<div style="padding:28px 24px 20px;border:1px solid #ECEBE7;border-radius:24px;background:#ffffff">'
        '<h1 style="margin:0 0 14px;font-size:22px;line-height:1.25;font-weight:600;letter-spacing:-0.01em;color:#151411">%s</h1>%s'
        '<p style="margin:18px 0 18px"><a href="%s" style="display:inline-block;padding:16px 26px;border-radius:18px;background:#151411;color:#ffffff;font-size:16px;font-weight:600;text-decoration:none">%s</a></p>%s'
        '</div>'
        '<p style="margin:16px 4px 0;font-size:13px;line-height:1.5;color:#6E6E68">%s</p>'
        '</div></div>') % (e(heading), p, e(link, quote=True), e(button), s, e(foot))
    return text, page


def _message(subject, heading, paragraphs, button, link, small, foot):
    text, page = _page(heading, paragraphs, button, link, small, foot)
    return {"subject": subject, "text": text, "html": page}


ASKED = "You got this email because a price was asked for on huequote.com with this address. If that was not you, ignore it; nothing more is needed."


def request_in(first, token, n, one, many, rooms, low, high, until, reaching):
    """To the customer, right after sending: where the request stands and the link that is theirs alone."""
    paragraphs = ["Hi %s, your request went to the %s you picked.%s" % (first, count(n, one, many), " It covers %s: %s." % (count(len(rooms), "room", "rooms"), ", ".join(rooms)) if rooms else ""),
                  "Your AI estimate is %s to %s. It is an estimate until a %s confirms it." % (money(low), money(high), one),
                  "We will email you when one of them replies. You can look any time."]
    if reaching:
        who = ("That %s is" % one if n == 1 else "They are") if reaching == n else "One of them is" if reaching == 1 else "%d of them are" % reaching
        paragraphs.insert(2, "%s not on HueQuote yet. We are reaching out to them for you." % who)
    return _message("Your request is in", "Your request is in", paragraphs, "See my request", "%s/status.html#%s" % (site(), token),
                    ["Nobody calls you until you choose a %s. The request is open until %s." % (one, until),
                     "Keep this link to yourself: whoever has it can see the request, choose a %s or withdraw it." % one], ASKED)


def replied(first, token, who, answer, price, note, done, n, one, many, again):
    """To the customer, when a pro answers. `who` is the business's name, or None for a pro from Google's list."""
    name = who or ("one of the %s you picked" % many if n > 1 else "the %s you picked" % one)
    said = {"accept": "will do it at the estimate, %s" % money(price) if price else "will do it at the estimate",
            "counter": "would do it for %s" % money(price) if price else "sent a price",
            "visit": "needs to see the job before giving a price"}[answer]
    paragraphs = ["Hi %s, %s %s: %s." % (first, name, "changed their reply" if again else "replied", said)]
    if note:
        paragraphs.append("Their note: “%s”" % note)
    if n > 1:
        paragraphs.append("%d of the %d you picked %s replied so far." % (done, n, "has" if done == 1 else "have"))
    heading = "A %s %s" % (one, "changed their reply" if again else "replied")
    return _message(heading, heading, paragraphs, "Compare and choose" if n > 1 else "See the reply", "%s/status.html#%s" % (site(), token),
                    ["Nobody calls you until you choose. The job agreement is between you and the %s you choose." % one], ASKED)


WORK = {"painter": "painting", "flooring": "flooring", "general": "paint and flooring"}


def new_job(greeting, business, link, first, town, trade, rooms, price, until):
    """To a pro who asked for job alerts, when a customer picks them. First name and town, and nothing else of the customer's."""
    what = "a project of %s" % count(len(rooms), "room", "rooms") if rooms else "one room"
    subject = "New %s request in %s" % (WORK[trade], town)
    return _message(subject, subject,
                    ["Hi %s, %s in %s picked %s for a price on %s work: %s." % (greeting, first, town, business, WORK[trade], what),
                     "The AI estimate is %s. The pictures, the colors and the sizes are on your job page. Say yes to that price, give your own, or say you need to see it first." % money(price)],
                    "Open the job", "%s/job.html#%s" % (site(), link),
                    ["You see their first name and town. How to reach them comes to you only if they choose you. The request is open until %s." % until,
                     "This link is for %s alone." % business],
                    "You got this email because %s asked for job alerts from HueQuote. To stop them, reply to this email." % business)


def chosen(greeting, business, link, first, town, price, fee=None):
    """To a pro who asked for job alerts, when the customer chooses them. How to reach the customer is on the job page, not here.
    V65: with a fee due, what it is and how long there is to pay it; with the first one free, that it is, and what comes after."""
    subject = "%s in %s chose you" % (first, town)
    how = "How to reach them is on your job page now."
    if fee and fee.get("state") == "due":
        how = "It is %s to see how to reach them, on your job page. You have %d hours. After that they can choose another pro." % (money(fee["cents"] / 100), fee["hours"])
    elif fee and fee.get("state") == "free":
        how += " This first lead is free. After it, a lead is %s when a homeowner chooses you." % money(fee["cents"] / 100)
    elif fee and fee.get("state") == "credit":
        how += " Your credit paid for this lead."
    return _message(subject, subject,
                    ["Hi %s, %s in %s chose %s%s." % (greeting, first, town, business, " at %s" % money(price) if price else ""),
                     how],
                    "Open the job", "%s/job.html#%s" % (site(), link),
                    ["The job agreement is between you and the customer."],
                    "You got this email because %s asked for job alerts from HueQuote. To stop them, reply to this email." % business)


def picked_up(first, token, business, one):
    """To the customer (V65), when the pro they chose has picked the job up: the pro has their details now, and theirs are on the request page."""
    heading = "%s has your details" % business
    return _message(heading, heading, ["Hi %s, %s picked up your job and can contact you now." % (first, business), "How to reach them is on your request page."],
                    "See how to reach them", "%s/status.html#%s" % (site(), token), ["The job agreement is between you and them."], ASKED)


def not_picked_up(first, token, business, one):
    """To the customer (V65), when the pro they chose did not pick the job up in time: the request is open again."""
    heading = "Choose another %s" % one
    return _message(heading, heading, ["Hi %s, %s did not pick up your job in time, so your request is open again." % (first, business),
                                       "They did not get your phone or email. You can choose another %s, or wait for more replies." % one],
                    "Open my request", "%s/status.html#%s" % (site(), token), ["Nobody calls you until you choose."], ASKED)


def bad_contact_asked(business, reason):
    """To the owner (V66): a business says a lead it paid for had a bad contact. What it wrote, and how to reach the homeowner, are on the owner page, not here."""
    return _message("A pro reported a bad contact: %s" % business, "A pro reported a bad contact",
                    ["%s says a lead it paid for had a bad contact: %s." % (business, reason[0].lower() + reason[1:])],
                    "Open the owner page", "%s/admin.html" % site(),
                    ["Give a credit or decline on the Pros tab. A credit pays for their next lead. No money is sent back from here."],
                    "Sent to the owner’s address. Set OWNER_EMAIL to another address to move these, or to off to stop them.")


def bad_contact_decided(greeting, credited, cents, note, used):
    """To the business (V66): what HueQuote decided about its report, with the owner's note if there is one."""
    if credited:
        paragraphs = ["Hi %s, HueQuote looked at the bad contact you reported and gave you a %s credit." % (greeting, money(cents / 100)),
                      "It paid for the lead that was waiting for you: how to reach that homeowner is on its job page now." if used
                      else "It pays for your next lead: the next time a homeowner chooses you, there is nothing to pay."]
    else:
        paragraphs = ["Hi %s, HueQuote looked at the bad contact you reported and did not give a credit for it." % greeting]
    if note:
        paragraphs.append("The note from HueQuote: %s" % note)
    return _message("About the bad contact you reported", "About the bad contact you reported", paragraphs, "Open my dashboard", "%s/" % site(), [],
                    "You got this email because a bad contact was reported on huequote.com with this account.")


def join_asked(business, trade, zips, again):
    """To the owner (V62): a business account asked to be listed for leads. No way to reach it is in the email: that is on the owner page."""
    some = ", ".join(zips[:6]) + (" and %d more" % (len(zips) - 6) if len(zips) > 6 else "")
    return _message("A pro asked to be listed: %s" % business, "A pro asked to be listed",
                    ["%s, a %s, asked to be listed for leads%s." % (business, trade, " again, with changes" if again else ""), "They cover %s: %s." % (count(len(zips), "zip code", "zip codes"), some)],
                    "Open the owner page", "%s/admin.html" % site(),
                    ["Approve or decline on the Pros tab. Only a business you approve is shown to homeowners. The registration number is yours to check."],
                    "Sent to the owner’s address. Set OWNER_EMAIL to another address to move these, or to off to stop them.")


def join_listed(greeting, business, trade, certificate=False):
    """To the business (V62): it was approved. If it said it is insured, how to have that shown to homeowners."""
    return _message("%s is listed on HueQuote" % business, "You are listed",
                    ["Hi %s, %s is now listed on HueQuote as a %s." % (greeting, business, trade),
                     "Homeowners in the zip codes you cover can pick you for their job. When one does, we email you the job at this address."]
                    + (["You told us you are insured. To have “Insurance on file” shown to homeowners, reply to this email with your certificate of insurance."] if certificate else []),
                    "Open my dashboard", "%s/" % site(),
                    ["You can pause your listing or change your area from your dashboard at any time."],
                    "You got this email because a listing was asked for on huequote.com with this account.")


def join_declined(greeting, business, note):
    """To the business (V62): it was not approved, with the owner's note if there is one."""
    paragraphs = ["Hi %s, %s was not listed on HueQuote this time." % (greeting, business)]
    if note:
        paragraphs.append("The note from HueQuote: %s" % note)
    paragraphs.append("You can change what you sent and ask again from your dashboard.")
    return _message("About your HueQuote listing", "About your listing", paragraphs, "Open my dashboard", "%s/" % site(), [],
                    "You got this email because a listing was asked for on huequote.com with this account.")


def outreach(first, town, zip_code, n, one, many):
    """To the owner, when a request names pros from Google's list who have not joined: they are not written to, so it is the owner's to pass on."""
    subject = "Outreach: %s to reach for %s in %s" % (count(n, one, many), first, town)
    return _message(subject, "%s to reach" % count(n, one, many).capitalize(),
                    ["%s in %s (%s) picked %s from Google’s list. Nobody on that list is written to by the app." % (first, town, zip_code, count(n, one, many)),
                     "Each one’s job link is in your Outreach list, ready to copy."],
                    "Open the owner page", "%s/admin.html" % site(), [],
                    "Sent to the owner’s address. Set OWNER_EMAIL to another address to move these, or to off to stop them.")
