# HueQuote (painting-engine)

A room photo goes in, the walls come out repaintable. One web page (`index.html`) plus a small
Python backend (`ai_beta/`) that talks to two AI services. The name on screen is HueQuote
(it was "paint studio" until V31 and HomeQuoter until V49; the repository keeps its name).

**Addresses (V49).** The pages are published by GitHub Pages and the backend runs on Railway. The
backend answers the pages at three addresses and no others: `https://huequote.com`,
`https://www.huequote.com` and the first test address, `https://gene833.github.io` (`ORIGINS` in
`ai_beta/app.py`). It names the one address that asked, never a list. Moving the pages to
huequote.com is then three settings and no code: the custom domain in the repository's Pages
settings, the DNS records at the registrar, and the new address under "Authorized JavaScript
origins" on the Google sign-in client. Saved sign-ins belong to an address, so people sign in once
more at the new one; their projects are kept on the server and come with them.

## The look

One look for every page, set in `match.css` (the app, the customer's status page, the pro's job
page, the owner page, terms and privacy) and in the style section of `index.html`:

- One typeface, Geist, in weights 400, 500 and 600, with big tight headlines. The font files are
  kept with the site in `vendor/geist/` (SIL Open Font License, copy alongside), so no page
  fetches a font from anyone else.
- Page `#FAFAF9`, text `#151411`, grey text `#55554F` and `#6E6E68`, hairlines `#ECEBE7`. No
  green: `--brand` is the same near-black as the text.
- The main button is near-black with white text, 54px tall, corners 18px. Cards are white with
  soft shadows and 24px corners. Chips and small buttons are fully rounded.
- A frosted glass panel (`.glass`) for anything that floats on a picture.
- Google's attribution keeps its own type, as Google requires.

The two old pages, `paint-flow.html` and `classic.html`, keep their earlier look and name.
V31 changed the look only. V32 lays the room screen out anew (see "The room screen" below). The
questions, the price and the pros keep their V31 layout until later passes.

**The lock.** The restyle moves and redraws the buttons; it must not change how the app talks to
its AI services or how the room is painted. `tests/lock.json` is a record of V31, taken before the
layout was touched: the text of the 70 functions that read a photo, lay paint and floors, move and
remove things, keep the undo history, work out the price and talk to the server, and of the 14
tables they work from; the picture after each of 20 steps of one fixed run on the test room; and
every message the page sent to the server during it. `tests/browser_lock.py` runs the same steps
on the current page and fails on any difference: a letter, a pixel or a byte. A restyle pass is
merged only when the lock holds. (`finish()`, which sends "Make it real", is not among the 70
because one of its error messages named the old Looks tab; what it sends is held by the messages.)

## Pages

- `index.html` is the main page: the visualizer. A door with one button, a photo, then the room,
  where walls, trim, floors and furniture can be changed, priced and sent to local pros. See
  "The visualizer" below.
- `paint-flow.html` is the earlier paint-only customer flow, kept at its own address: start,
  photos, AI at work, colors, questions, price, painters. Its contractor view is at
  `#contractor`; contractor rates saved there in the browser also drive the visualizer's
  painting price on that device.
- `lab.html` is the visualizer's old address. It forwards to the main page.
- `classic.html` is the first single-page tester layout, kept as it was: manual outlines, the
  hand-drawn sample room, project import, touch-up-only test, connection check.

All of them talk to the same backend.

- `terms.html` and `privacy.html` are the plain-language terms and privacy notice.
- `estimate.js` is the estimate math, shared by `index.html` and `paint-flow.html`.
- `status.html`, `job.html`, `admin.html` (with `match.css`) are the painter-matching pages: the
  customer's status page, the painter's private job page, and the owner page. See below.

## How a photo is processed

1. **Touch-up** (`/api/retouch`, OpenAI image edit). Fixes exposure and color, optionally clears
   furniture. The result is requested in the photo's own shape and resized to match it exactly.
2. **Find surfaces** (`/api/segment`, Fal.ai SAM 3.1). One request per kind of thing: wall, ceiling,
   baseboard, door frame, window frame, crown molding, door, window, furniture, light fixture,
   picture frame, curtain, window blinds, electrical outlet, television, floor. Furniture, pictures, curtains and
   blinds are also returned one by one, so the page knows what was tapped, as is a TV that hangs
   on a wall. Whatever sits on a piece of furniture (a TV on a stand, a lamp, anything nobody
   could name that touches it from above) is counted as part of that piece, so removing the
   piece takes it too. The floor is only detected to keep it out of that step.
3. **Clean up the outlines** (`ai_beta/refine.py`, runs on the server, no AI call):
   - closes thin gaps between two surfaces
   - takes trim and cover plates the detector missed back out of the walls
   - turns nearly straight edges into straight lines, placed on the real edge in the photo
   - moves outlines the last few pixels onto the photo's own edges
   - sends soft, anti-aliased edges to the browser
4. **Recolor in the browser.** Colors switch instantly with no further AI calls.
5. **Remove things on request** (`/api/edit`). There are two methods, chosen by what is removed.
   - **Furniture, or a big thing asked for by name: the whole photo is redrawn.** The image model
     gets the photo with the selected pieces outlined and is told to remove them with everything
     on or attached to them (bedding, lamps, what stands on them), and to keep the rest of the
     room as it is. The result replaces the photo, and the photo is then analyzed again from
     scratch (step 3), so walls and the list of things match the new picture. Paint stays on the
     wall it was on, and Keep marks are carried over by kind and place. "Empty the room" is the
     same step without outlines: everything movable goes.
   - **Flat things on a wall (pictures, blinds, curtains, a TV): only that spot is patched.** The
     model redraws the area around the thing, the server blends that area back so the rest of the
     photo is the customer's own pixels, anything that is to stay keeps its own pixels, the wall
     and baseboard that became visible are added to the outline, and the wall light is evened out
     where the thing was.

   Typed requests are read on the page; only the name of the thing ("rug") is sent, and it is used
   to find the thing, not to instruct the image model.

## Room scan

Once a room's photos are ready, the page sends them all together to a vision model
(`ai_beta/scan.py`, `/api/scan`) while the customer tries colors. It returns a rough size judged
against things of known size (doors, outlets, beds), counts of doors, windows and closets, the
shape of the room and ceiling, whether the walls are dark, and visible damage.

- The questions screen opens with "From your photos: about 14 × 12 ft, 8 ft ceiling, 2 doors,
  1 window" already picked. The customer can pick Small, Medium or Large instead, or type exact sizes.
- "What we noticed" lists the findings. Holes, cracks, stains and peeling add a "Wall repairs"
  line at the contractor's repair rates; dark walls under a light color add a primer coat. The
  customer can untick anything that is not there.
- With nothing noticed, the estimate arithmetic is exactly what it was before.
- The painter's job file says where the size came from and lists what was noticed.
- It is an AI guess, never a measurement, and the page says so. Everything the model returns is
  clamped, checked against fixed lists and stripped before the page sees it.
- If the scan fails or is over budget, the questions work as before, with no message.

## Connecting a customer with a local painter

After the estimate, the customer can send the job file to up to three painters
(`ai_beta/match.py`). Painters the owner has marked Verified come first. When fewer than five
cover the zip, top-rated painters from Google fill the list (`ai_beta/places.py`).

1. **Customer.** Price screen → zip code → pick up to three Verified painters who cover that zip →
   first name, town, and a phone or email → a private status page (`status.html#code`).
2. **Painter.** Each picked painter has a private link (`job.html#code`) to the job file: photos
   (with the chosen colors, and as the room is), what to paint, colors, room size and the AI
   estimate. Three replies: do it at this price, do it for another price, or need to see it first,
   with an optional note. A reply can be changed until the customer chooses.
3. **Choosing.** The customer sees the replies side by side and chooses one. Only then are
   contact details shared, both ways, and the job is marked matched. The other painters see that
   the request is closed.
4. **Owner.** `admin.html` (owner password): add and edit painters, and a jobs list with each
   reply and the links to copy.

Rules the server keeps:

- A painter gets first name and town only, until the customer chooses that painter. The server
  does not send the phone or email to anyone else's page.
- Links are 32-character random codes in the part of the address after `#`, which browsers do not
  send to the web host. Nothing can be opened by guessing an id.
- A request stays open for 30 days. After that, or when the customer withdraws it, the photos
  are deleted, and so are the contact details unless a painter was chosen.
- The owner's rates are stripped from the job file before it is stored. Painters see the estimate,
  not how it was built.
- Nothing is sent to anyone. Alerts by email or text come in a later pass; until then the owner
  copies links from the jobs list.
- Matching is by zip code. Towns are shown to customers but not used for matching yet.

### Three trades

A job goes to one kind of pro, decided by what is in it (the lab is the only page with floors,
so the customer page always sends paint jobs):

| The look has | Goes to | Google is asked for |
| --- | --- | --- |
| Paint only | Painters | `house painters near <zip>`, by Google's own `painter` category |
| A floor only | Flooring companies | `flooring installers near <zip>` |
| Paint and a floor | General contractors, so one company does the whole job | `general contractors near <zip>` |

- Each pro record has one trade (owner page → Pros → Trade). A record from before trades is a
  painter. Customers are only shown pros of the trade their job needs, and the server refuses a
  job sent to a pro of another trade.
- Google's place types (read December 2026): `painter` can be asked for by type.
  `general_contractor` is a type Google only reports back, so the search is by words and each
  result is kept only if Google lists it as a general contractor. There is no flooring type at
  all, so a result is kept only if its name, or the category words Google shows for it, has a
  flooring word (floor, carpet, tile, hardwood, laminate…), and hardware and department stores
  are left out. The owner page's "Check the Google list" has a trade picker to see what each
  search returns for a zip.
- The job file carries the estimate line by line (`lines`: painting, new floor, old floor out,
  stairs, furniture), each a range. The one price a pro says yes to is the painting estimate
  plus the middle of each other line.
- The words on every page follow the trade: "Only the flooring companies you pick will see your
  project…", "Flooring job in <town>", and so on.

Still to come: alerts (pass 3), painter stats and price differences by town (pass 4).

### Top rated on Google

Shown under its own heading, "Top rated on Google near [zip]", in its own box with "Google Maps"
attribution. These businesses are never called "our painters".

- **Google's official Places API (New) only.** One Text Search per list, restricted to the
  `painter` type. Nothing is scraped.
- **Live, and nothing kept but the place ID.** Ratings, names and phone numbers are looked up
  each time they are shown. The database stores a Google place ID and nothing else from Google.
  A zip code's centre point is held in memory for up to 25 days (Google allows 30).
- **Ranking.** Rating and number of reviews together: 4.8 from 200 reviews ranks above 5.0 from 3.
  Only open businesses Google lists as painters, rated 4.0 or higher with 3 or more reviews,
  within 25 miles of the zip.
- **Never messaged.** A painter from this list has not agreed to hear from anyone. A request for
  one goes on the owner's Outreach tab with the painter's phone (live from Google) and the job
  link to copy. The owner calls or texts them. Status: not called, called, not interested, joined.
- **Joined** opens the add-painter form. The owner types in what the painter gave them (Google's
  listing is shown for reference and is not copied). Saving makes a painter record and moves
  every request waiting on that listing to it. **Not interested** takes them off customers' lists.
- **Costs are capped.** Every call to Google counts against `GOOGLE_DAILY_LOOKUPS`. Past the cap,
  or if Google refuses, the Google section is simply left out.
- `terms.html` and `privacy.html` carry the statements Google's terms require. They are
  plain-language preview text and should be reviewed before a public launch.
- Google prefers its Maps logo for attribution. The text "Google Maps", styled to Google's rules,
  is used until the official logo file is added.

## The visualizer

`index.html`, the main page. It rebuilds a photo as layers on a simple stage, changes things
instantly, then lets AI finish the picture. One photo is enough.

**The door.** The first screen asks for nothing: a drawn room that changes by itself (as it
was, then three looks), one button ("Try it on your room"), and three promises (free to try, no
sign-up, nobody calls until the customer says so). The button opens the phone's camera or
photo library. Only after a photo is picked does the page ask for the access code (while this
is a private preview) and the yes to the photo being sent to OpenAI and Fal.ai.

**The wait and the tour.** While the photo is read (about half a minute) the customer sees their
photo small on top with a light passing over it and a bar that nears the end and waits there (an
estimate, not a count). The rest of the screen is a tour of what can be done in the room and
how, played on the drawn room from the door with a finger doing each thing: tap a wall to paint
it, tap the floor for a new one, tap furniture to move it or take it out, or just say it, make it
real, then see your price. Each step builds on the one before and moves on by itself; the dots
jump to a step. The room opens the moment it is ready, wherever the tour is. The "?" on the
photo plays the same tour again, with "Got it" to close.

**The sample room.** The owner can save the room on their screen as the sample room: open a
room from a photo of their own, then "For the owner" at the foot of Versions → owner password → "Save as
the sample room" (`POST /api/match/admin/sample`; a new one replaces the old; "Remove the sample
room" takes it away). The server keeps the photo, its outlines, the emptied room and the size,
re-saved as plain pictures. When there is one, the door shows "or play with a sample room"
(`GET /api/match/sample`, no access code). In it colors, floors, taking things out and the price
all work with no photo, no code and no AI call; "Make it real", typed requests the AI has to
draw, 3D and sending to a pro say they work on the customer's own photo and lead back to the
door. Use only a photo you have the right to show publicly.

**It opens as the photo (V34), and no looks are offered (V36).** The room opens exactly as it
was taken: no color and no floor is put on it, and "See my price" stays grey until a color or a
floor is chosen. From V26 the room opened on the first of three ready-made looks, and from V34
the looks waited in Versions; in V36 the owner took the section out. What worked a look out and
put it on (`IDEAS`, `pickIdeas()`, `putIdea()`, `ideaNow()` in `index.html`) is kept as it was:
it is part of what the lock holds fixed, and the lock's run still uses it, so the section can
come back without touching it.

One thing follows from opening with no floor on: when the furniture-free picture arrives (about a
minute in), `emptyRoom()` reads the floor's direction again from it, as it was written to do
"while no floor is laid". From V26 to V33 a look's floor was always on by then, so that reading
never ran; now it does, unless the customer lays a floor within that first minute. In the test
room the default direction of the boards moves from 80° to 65°.

**The room screen (V32).** On a phone the photo is pinned to the top of the screen, edge to edge
and whole (never cropped: where a photo leaves room, a soft copy of itself fills it), and the
panel under it is one white sheet. Floating on the photo are a few small controls, kept light so
the photo shows (V33): 36px buttons of thin glass, half as white as glass elsewhere and barely
frosted.
- Back, top left. From the price it returns to the room. From the room it leaves for a new photo,
  and asks for a second tap first, since the room is not kept.
- "?", top right: a plain question mark with no circle. It replays the tour.
- "See my photo", bottom left: the photo as it was taken against the room as it is now, with a
  line to drag. The same button goes back. Only while it is on, each side of the line carries a
  small label ("Your photo", "Now").
- Share, Undo and Redo, bottom right.

Nothing else is written on the photo: no chip saying what the picture is, and no strip of steps.

**Room to spare: a tablet and a computer (V38).** The room screen has three arrangements, all of the same
parts, and the phone's is untouched. The styles and the script agree on one line: a phone, or anything held
upright, is `(max-width:899px), (orientation:portrait)`.

- *From 700px wide* nothing slides sideways: every main color shows at once in a grid that ends in Custom and
  All, and every floor of the type shows at once. The arrows that used to push the rows along are gone.
- *A tablet held upright* keeps the phone's order (photo on top, tabs at the foot) with a bigger photo, Paint
  beside Floor, and buttons that are not stretched from edge to edge.
- *A wide screen held sideways* (a computer, a tablet on its side) is a workspace, and the page itself never
  scrolls. The photo fills the left, as large as it can go whole (`--ar`, the photo's shape, is set by
  `render()`); the tools are one panel on the right that takes the width the photo cannot use, between 400
  and 780px (`--panel`). The panel's top part (`#pane`) scrolls by itself; Ask and the two main buttons stay
  at its foot (`#dock`). From 660px of panel, Paint sits beside Floor and the price beside the pros. The
  pictures of the visit are a strip under the photo (`#versionStrip`; on a phone they are the Versions tab,
  and `renderVersions()` fills whichever is in use). The bar for picked furniture lies over that strip, so
  the photo never changes size.

`#actionBar` now lives in the panel (`#dock`) rather than under the photo; on a phone it is pinned to the
bottom of the screen as before, so nothing there moved. None of this touches the engine: the lock holds.

**One request to pros for the whole project (V51).** The third of three passes on rooms in a project.
`ai_beta/accounts.py` (the request), `ai_beta/match.py` (the job), `account.js` (the rooms step) and
`job.html` (the pro's page), with checks in `tests/test_project_request.py` and a walk-through in
`tests/browser_rooms.py`, run with `ROOMS=send` on a server just started.

- *Which rooms go.* On the price screen of a project with several rooms, "Get this project confirmed by a
  local …" first asks which rooms go (`#sendPop`). Every room that has a price is ticked; a tap leaves one
  out, and it stays in the project. A room with nothing picked, or with a question still open, says so
  and opens from its line. The kind of pro is the one the ticked rooms need together: all paint,
  painters; all floors, flooring companies; any mix, general contractors. Then the steps are the ones a
  one-room request has: zip code, pros, where a reply should go. A project of one room, a room that is
  in no project and a visitor who is not signed in send one room, exactly as before.
- *What is sent.* `POST /api/account/projects/<id>/request` with who is asking and, for each ticked
  room, its id and its job file (the one `jobFile()` in the page puts together for a one-room request;
  for a room that is not open, from what is kept of it, by the page's own sums). No picture is in the
  request. The server takes each room's two pictures from what the account keeps of it: part `look`,
  the room as it stands, and part `before`, the photo it began as (at most 1280 px, kept up as the
  room is saved; a room may now hold 16 parts). Room names, the order and the totals are the server's:
  the project's price and range are the sums of the rooms'.
- *A room kept before V51* has a price but no picture to send. Its line says "Open it once so its
  picture can be sent"; opened, it is kept again with both pictures, without any AI, and can go. The
  server refuses a request that names such a room, and says which room.
- *The job is a copy.* `jobs.details` holds every room's file under `rooms`, with `project` (its name
  and how many rooms). Changing, renaming or deleting the rooms or the project afterwards changes
  nothing that was sent. `jobs.project_id` and `jobs.user_id` say which project and account it came
  from (cleared when that project or account is deleted; the request itself stays until it runs out or
  is withdrawn from its own page). They are what My projects goes by to show replies inside the
  project (V52, below).
- *The pro's page* shows the project room by room: each room's name, its two pictures, its estimate
  line by line, what is wanted, its colors and its size. The price to say yes to, or to answer with
  another, is one price for all of it. A job page a browser still holds from before V51 reads the keys
  a one-room file has; they are all there, with one line for each room. The customer's page lists the
  rooms that went, each with its estimate. The owner's Outreach and Jobs lists say "project (N rooms)".
- *Who may send.* Signed in, the project one's own, and the access code while the preview is private.
  The page sends both keys itself and tells a session that has run out from a code that was not
  accepted. The checks on name, town, phone, email, zip and the pros picked are the ones a one-room
  request has (`read_request()`), in the same order and words, and a refusal writes nothing.
- Nothing of the engine is changed and the lock holds: a one-room request is byte for byte what it
  was. An older page with the new `account.js` sends one room, as it did. Checked on PostgreSQL 16 with a
  database made by the V50 code: the two new columns are added, a V50 request still reads, and a project
  whose rooms were kept by V50 is refused until its rooms are kept again.

**The customer tries other looks from the proposal (V57).** A "Try other colors" button under each
before and after on the proposal opens that room in the editor, with the look the business sent.
The copies are kept by `ai_beta/proposals.py`; the way in, the yes before an AI step and the shared
room loader are in `account.js`; the note, the waiting card and the pop-up are in `index.html`; the
button is in `proposal.html`; the business's switch is in `pro.js`. Checks in `tests/test_try.py`, a
walk-through in `tests/browser_try.py`.

- *What the proposal keeps for it* (`proposal_parts`, `proposal_blobs`): for each room, the photo it
  began as, the picture it is now when that is an AI picture, what is under its furniture, and an
  index with where its colors and floor stand. Left out: the other pictures of the business's visit,
  its rates, what it changed by hand in the price and its answers to the price's questions. A part
  is kept once for an account however many of its proposals use it. Up to 150 MB an account; past
  that a proposal goes out without the button and the business is told. Withdrawing a proposal, or
  deleting the account, lets its copies go. A proposal made before V57 has no copy and no button.

**Buying more rooms and AI pictures (V58, pass 1: test money only).** When an account has used its free rooms
or AI pictures, the server's refusal says that more can be had, and the page brings up a pop-up with the one
pack there is: $9 for 15 AI pictures and 3 rooms, used after the free ones, never expiring. Previews, the
price and sending to pros stay free.

- `ai_beta/pay.py`. The payment is made on Stripe's own page (Checkout). The app sends Stripe what is sold,
  its price and a reference of its own: no name, no email, and it never sees a card. What was bought is added
  only when Stripe says the payment is paid: on the way back from the payment page, and again when the
  account's allowance is read while a payment is still open (so a tab closed after paying loses nothing).
  A payment is counted once. Coming back without paying closes that payment page at Stripe.
- **Test money only.** `STRIPE_KEY` must be a test key from a Stripe sandbox (`sk_test_…` or `rk_test_…`).
  Any other key is refused, and a payment Stripe reports as live is not counted. `/healthz` says where
  buying stands in one word (`pay`: `off`, `test`, `not a test key`, `waiting for free use`), never the key.
  Buying is on only with that key **and** `FREE_USE=on`: it is what follows the free ones.
- `ai_beta/allow.py` keeps what an account bought and has not used beside its free count (`pack_rooms`,
  `pack_pictures`), and takes from it only once the free ones are gone. The access code is never counted.
- The page (`account.js`, `#payPop` in `index.html`): the room that is open is saved to My projects first,
  the buyer goes to the payment page, and on the way back the same room opens again. My projects says what
  is left, with "Get more" beside it. A page from before V58 that a browser still holds has no pop-up and
  shows the server's words, as before.
- Deleting the account deletes what was left of a pack and any unfinished payment; the record of a finished
  payment stays for the books, tied to no account.
- Checks: `tests/test_pay.py` (with `tests/fake_stripe.py`, a stand-in for Stripe), and in a browser
  `tests/browser_pay.py` against `PAY=on FREE_USE=on FREE_ROOMS_ACCOUNT=1 FREE_PICTURES_ACCOUNT=1 python tests/run_local.py`,
  where the payment page is a stand-in on this machine. Still to come: the monthly plan, then real cards.

**The furniture loading bar (V59).** A room opens with its colors and floor ready to change, while its furniture
is still being got ready to move (about a minute with the real AI). For that time a small glass bar stands at the
top of the photo, "Furniture is loading", filling by the clock as the other bars do; when the furniture is ready it
says so for a moment and goes. It only reads `S.pic.emptying`: nothing about getting the furniture ready changes,
a tap where it stands goes through to the photo, and the sample room never shows it. Check:
`tests/browser_furnbar.py`.

**The monthly plan (V60, pay pass 2: test money only).** The pay pop-up has a second choice beside the pack:
$15 a month for 30 AI pictures and 6 rooms each month. The order of use is the free ones, then the month's, then
the pack. What is not used in a month does not carry over. One plan for an account.

- It is started on Stripe's payment page like the pack (Checkout in subscription mode; Stripe asks for the email
  there, the app sends none) and counted only when Stripe says the first month is paid, and that the plan it
  started is the one that was sold.
- **Where a plan stands is Stripe's to say**, and the app asks when it needs to know (`sync` in `ai_beta/pay.py`):
  when the month it knows of has run out (the next AI request asks first, so a renewed plan is found before a
  pack is touched or anything is refused), on the way back from Stripe's page for managing the plan, and every
  ten minutes when the allowance is read. A new month starts the count over. A payment owed puts the month's on
  hold; the free ones and a pack still work. A cancellation runs to the end of the paid month. There is no
  webhook: nothing needs to be set up at Stripe for the app to follow a plan.
- **Manage plan** in My projects opens Stripe's own page (its customer portal) to cancel or change the card. That
  page has to be switched on once in the Stripe dashboard (Settings, Billing, Customer portal), for the sandbox
  and later for live mode.
- Deleting the account cancels the plan at Stripe first. If Stripe cannot be reached the account is not deleted.
- `plans` table in `ai_beta/pay.py`; `ai_beta/allow.py` asks it through four small functions (`plan_left`,
  `plan_take`, `plan_due`, `plan_renew`). A page from V58 or V59 that a browser still holds offers the pack only.
- Checks: `tests/test_pay.py`, and `tests/browser_pay.py` (the stand-in server has a page for managing a plan too).
  To see a renewal in Stripe's sandbox without waiting a month: Subscriptions, the subscription, **Run simulation**.

**Sales on the owner page (V61).** Under the free-use line, `admin.html` says where buying stands and what has been
sold through the payment pages, as the app knows it: packs sold, plans on now (set to end, waiting for a payment),
ended, first months paid, the sum taken in, payment pages not finished, and what was bought as packs and is not used
yet. Counts and sums only (`GET /api/match/admin/pay`, with the owner's password). Renewals after the first month and
refunds are not followed by the app: Stripe's dashboard is the record of the money.

**Pros join (V62).** A business account can ask to be listed for leads, and the owner approves it. Until now only the
owner could put a pro on the list homeowners pick from.

- On the business dashboard the first card is **Leads**. "Get listed" opens one form: business name, trade (painting,
  flooring or general contractor), the zip codes covered, towns (optional), registration or license number, insured
  yes or no, and a name, phone and email. Name, phone and registration number start from My business. No card and no
  charge.
- The owner is emailed ("A pro asked to be listed", at most once an hour for one business, with no phone, email or
  number in it) and sees the ask on the owner page, Pros tab, under **Asked to join**, with Approve and Decline (a
  note can go with a decline). The business is emailed either way.
- Approve makes the business one of the owner's pros (a row in `painters`: Verified, job alerts by email), so matching,
  what homeowners see and the job emails are exactly as for a pro the owner added by hand. Nothing in `match.py`
  changed but the list of tables.
- "Insurance on file" is the owner's tick on the pro's row, as before. A business saying yes does not tick it (the
  approval email asks it to reply with its certificate); a business saying no takes the tick off.
- A listed business can pause and resume, and change its area and contact details, at once. A new business name, trade
  or registration number goes back to the owner, and the business is off the list until approved again.
- The owner can take any pro off the list as before (Verified or Active off); the business then sees "Listing is off".
  Making the account a home account pauses the listing. Deleting the account takes the business off the list and
  clears how to reach it; its name stays on requests it answered.
- `ai_beta/join.py` (`listings` table; `POST /api/account/listing`, `POST /api/account/listing/pause`,
  `GET /api/match/admin/joins`, `POST /api/match/admin/joins/<id>`); the account's own reads carry `listing`. A page
  from before V62 that a browser still holds shows no Leads card.
- Checks: `tests/test_join.py`, and `tests/browser_join.py` (business, owner page, what a homeowner is offered).

**Leads in the dashboard (V64).** A listed business sees, under its Leads card, the requests homeowners sent to it:
first name and town, when, the rooms of a whole-project request, the AI estimate, and where each stands (New, You
replied, Chose you, Closed with the reason). "Open and reply" opens the business's own job page in a new tab, the same
link its job email carries; back on the dashboard the list is read again at once. New ones come first, then chosen,
then waiting, then closed; five show, or every open one up to twelve, with "Show all". The account's own reads carry
`leads` (`join.py`, forty at most, newest first); reading the list does not mark a job opened, and nothing in it says
how to reach the customer. No money in this pass. Checks: `tests/test_join.py`, `tests/browser_leads.py`.

**The lead fee (V65), test money only.** A business that joined with its own account pays to see how to reach a
homeowner who chose it. Replying is free; the first time it is chosen is free; after that it is $30, paid on Stripe's
payment page within 48 hours of being chosen.

- Until it is paid, neither side is given the other's phone or email. The business's job page says what to pay and by
  when; the homeowner's page says the business has been told and until when. Paid: both are given how to reach each
  other, and the homeowner is emailed.
- Not paid in 48 hours: the request is open again (for a week at least), the homeowner is emailed, and that reply is
  closed for this request and cannot be chosen again.
- The fee is said before it is owed: on the Leads card and the join form, on the job page before replying, and in the
  "chose you" email. The homeowner's confirm step says when a business has up to 48 hours.
- Nobody else pays: pros from Google's list and pros the owner added by hand are as before. With the fee off (no
  sandbox `STRIPE_KEY`, or `LEAD_FEE=off`) everything is as before V65, and a fee that was due is not asked for.
- `ai_beta/leadfee.py` (`lead_fees` table; `POST /api/match/pick/<token>/unlock` and `.../unlocked`); `match.py` calls
  it through `match.fees` at five points (a request is read, a pro is chosen, a job page is read or replied to).
  `/healthz` says `lead_fee: test` or `off`. No webhook and no clock: Stripe is asked when the business comes back,
  when its job page opens and before a fee lapses; fees whose time is up are dealt with when anyone next reads a
  request, a job page or an account.
- The job's private link is never sent to Stripe: the business comes back to `job.html?paid=<our reference>` and its
  browser remembers which job that was.
- Checks: `tests/test_leadfee.py`, `tests/browser_leadfee.py` (with `PAY=on`).

**A bad contact, and the owner's lead-fee numbers (V66).** On a lead it paid for, a business can report a bad
contact from the job page: what was wrong (the phone or email does not work, it was not a real request, or something
else) and a few words. One report a lead, within 14 days of paying. The owner is emailed and decides on the owner page
(Pros tab, "Bad contacts reported", with the homeowner's phone and email there to check): give a credit, or decline,
with a note if they like; the business is emailed either way.

- A credit is one lead's fee. It pays at once for a fee of that business that is waiting to be paid (unless a payment
  page is open for it), and otherwise for the next time a homeowner chooses it: nothing to pay, no wait for the
  homeowner, and the homeowner's confirm step says nothing of 48 hours. Credits are never money back: what was paid
  through Stripe is not touched from here.
- The Leads card says how many credits are left; the job page says where a report stands.
- The owner page has a line of lead-fee numbers under the sales line (`GET /api/match/admin/fees`): free, paid and the
  sum, paid by a credit, waiting, not paid in time; reports waiting, credits given and unused, declined.
- `leadfee.py`: `lead_reports` table; `POST /api/match/pick/<token>/report`, `POST /api/match/admin/reports/<id>`.
- Checks: `tests/test_leadfee.py`, `tests/browser_leadfee.py`.

**"Registered" (V63).** The tag a homeowner sees on a pro that has a registration number said "NJ registered". Pros can
now join from any state, so it says "Registered".
- *The way in* (`proposal.html` links to `./#p=<token>.<room>`; `GET /api/proposal/<token>/room/<n>`
  and `.../parts/<name>`): read by the link alone, with no sign-in and no access code, and not
  counted as an opening. The page knows the address before anything is drawn, so neither the door
  nor a dashboard shows first. Opening the room asks no AI for anything.
- *It is a room from a proposal* (`S.from`, `quoted()` in `index.html`): no See my price, no Find
  pros, no rooms added to it. A note says the price is the one on the proposal, with the way back;
  the back arrow goes to the proposal, not to the door. The look being tried is held for the browser
  tab (`sessionStorage`), so going to the proposal and back does not lose it.
- *The other features are there, under the rules every new visitor has.* Before any AI step the
  visitor gives the yes a new visitor gives at the door, with the access code while the preview is
  private. The two buttons that start an AI step ask first; and any request that would send the
  room's photo to an AI before that yes is stopped where requests leave the page. After the yes,
  the allowance and its messages are the same as for anyone.
- *Signed in and saved,* the room is kept in the visitor's own account, in a project named for the
  business, and it stays a room from a proposal when opened again (`state.from` in its index).
- *The business's switch* on the Send a proposal form ("Your customer can try other colors and
  floors", Yes or No), remembered with its details (`business.edit`).
- *The engine is not touched* and the lock holds. Putting a kept room back on the screen is now one
  function, `revive()`, used by My projects and by this. A page from before V57 that a browser still
  holds has none of this and is left as it was. Checked on PostgreSQL 16 with a database made by the
  V56 code.

**The pro's dashboard (V56).** The third pass of the pro side: a business account's first screen.
The dashboard is in `pro.js` and `index.html`, the proposal card and what the dashboard asks of the
account in `account.js`, the won or lost mark in `ai_beta/proposals.py`. Checks in `tests/test_dash.py`
and `tests/test_proposals.py`, a walk-through in `tests/browser_dash.py`.

- *Where the door is.* For a business account the dashboard stands in the door's place (`#dash`,
  inside `#intro`, shown by the class `prodash` on the page). A visitor and a home account keep the
  door. A browser whose account was a business account last time gets the class before anything is
  drawn (`hqPro` on the device), so the door does not flash by; the dashboard is filled in when the
  account is read (`Acct.arrived`).
- *Needs you*, on top, most pressing first: the business's details if a proposal cannot go out
  without them; each proposal that waits (the price ran out, the customer opened it, the price runs
  out within three days, it sits unopened for three days); each room with no price yet.
- *A few numbers:* what is out with customers, how many of those were opened, and what was won in
  the last 30 days.
- *Proposals:* the same card as in My projects, sorted Open, Won, Lost, All.
- *Won or lost* (`POST /api/account/proposals/<token>/outcome`, `proposals.outcome`): the business's
  own mark, with Undo. The customer is told nothing and their page does not change.
- *Projects:* each with its rooms, what it comes to when every room has a price, and one tap to open.
  A kept room opens with no access code: none is needed until an AI is asked.
- *New estimate, My rates, My business* are one tap each. New estimate is the door's own photo step.
- *A room's summary says whether it has a price yet* (`summary.price`: `none`, `open` or `set`), and a
  business account's summary carries its own price whenever the room has one, not only while the
  price is on screen. A homeowner's is as before. A room kept before V56 does not say, so it is not
  listed as needing a price.
- *Nothing on the dashboard asks an AI for anything,* and the engine is not touched: the lock holds.
  A page from before V56 that a browser still holds keeps the door and the V55 proposal card.
  Checked on PostgreSQL 16 with a database made by the V55 code.

**A proposal to the pro's own customer (V55).** The second pass of the pro side: a link a business
sends its customer, with the room before and after, the scope of work and the price.
`ai_beta/proposals.py` (new) and `proposal.html` (new, the page the customer opens), with the form in
`pro.js`, the cards in `account.js` and two pop-ups in `index.html`. Checks in `tests/test_proposals.py`,
a walk-through in `tests/browser_proposal.py`.

- *My business.* What goes at the top of a proposal: name, phone, email, registration number
  (`users.business`, `POST /api/account/me` with `business`) and a logo (`logos`, `GET/POST
  /api/account/logo`; PNG, JPEG or WebP, made small on the server). Asked for the first time a proposal
  is sent; a name and a phone or email are needed, the rest is not.
- *Send a proposal*, on a business account's price screen. The open room is kept first, so the
  pictures are the ones the account keeps for sending (the parts `look` and `before`, as a request to
  pros uses since V51). A project of several rooms goes as one proposal: every room that has a price,
  the others named as left out. The form asks the customer's name, shows the scope the app wrote for
  each room (which color goes where, coats, who supplies the paint, the floor, the old floor, lines
  added by hand; every line can be reworded), whether the customer sees each line or only the total,
  how long the price is good for (7 to 90 days) and a note. The last two choices are remembered.
- *What is sent* (`POST /api/account/projects/<id>/proposal`): each room's id, scope, lines and total.
  A line carries what it is for, how much of it there is and what it comes to; never the rate. A
  smallest job or a total typed over is a line of its own, so the lines add up to the price. The room
  names and the pictures are the server's own. A proposal is a copy: changing the room, the rates or
  the business details later does not change one already made. 30 a day, 400 standing.
- *The link* (`proposal.html#<token>`, `GET /api/proposal/<token>`) opens for anyone who has it. HueQuote
  sends it to nobody: the business shares or copies it. With "only the total", no line's amount leaves
  the server. Each opening is counted for the business (how many, the first and the last), except its
  own. The page is not indexed and sends no referrer.
- *Before and after* on that page: the room as it was over the room with the look, and a line between
  them that a finger or a mouse drags; the arrow keys move it too.
- *My projects* lists each proposal under its project: who it is for, the price, whether it was opened,
  Open, Copy the link, Withdraw. Withdrawn, the link says so with the way to reach the business, and
  its pictures are deleted. Deleting the project leaves its proposals standing; deleting the account
  deletes them all.
- *Not here yet:* accepting on the page, deposits, a materials list. The agreement for the work is
  between the business and its customer, and the page says so.
- *The engine is not touched* and the lock holds. A page from before V55 that a browser still holds
  may load the new `pro.js` and `account.js`: both look for the new pop-ups first and leave that page as
  it was. Checked on PostgreSQL 16 with a database made by the V54 code.

**A business account's own price (V54).** The first pass of the pro side: `pro.js` (new, loaded after
`account.js`), a few hooks in `index.html`, the rates in `ai_beta/accounts.py`, with checks in
`tests/test_pro.py` and a walk-through in `tests/browser_pro.py`. A proposal to send to the pro's own
customer is the next pass; pros reached through the app's own requests are a different thing (`job.html`).

- *Home or business.* An account has had a kind since V42 ("My home" or "My business"); until now it
  changed nothing. My projects now says which it is and can change it. A home account sees what it
  always saw: an estimate, a range, at typical published rates, and the way to local pros. A business
  account sees a price: one number, from its own rates, and no "confirmed by a local painter".
- *My rates.* 26 amounts in six groups (painting by the square foot, foot or piece; repairs by the
  spot; floors installed by the square foot; taking out an old floor; stairs by the step; moving
  furniture and the smallest job). They start at the standard numbers, read from the page's own tables
  (`RATE_DEFAULTS`, the middle of `FLOOR_RATES`, `OLD_FLOOR`, `STAIR_RATES`, `FURNITURE_FEE`), so both
  prices start in the same place. Kept with the account (`users.rates`, `POST /api/account/me` with
  `rates`; known names only, each from 0 to 100,000; `null` puts the standard numbers back) and sent to
  that account alone.
- *The questions* before the price are the homeowner's four, in a pro's words ("Is the paint in your
  price?"); the answers are the same values in `S.ans`.
- *The price.* A line for each thing, with how much of it there is and the rate: walls, ceiling,
  baseboards, casings, doors, a primer coat when the page's own sums call for one, setup, paint by the
  gallon when the pro supplies it, furniture; a new floor (the pro's rate for the material, raised as
  the standard one is for wide planks, herringbone, large or diagonal tile), the old floor, stairs. How
  much of each comes from the page's own `estimate()` and `priced()`, the same as the homeowner's. A
  room that comes to less than the smallest job is raised to it; in a project of several rooms that is
  done once, on the project's total.
- *By hand.* Tap a line to type over what it comes to (it then says "Your price", and the rate's own
  amount is one tap back). Add a line: a repair at the pro's rate, one tap each, or anything in their
  own words. Type over the total. Correct the room's sizes (length, width, ceiling, doors, windows),
  and every amount that hangs on them follows. All of it is `S.pro`, kept with the room as its answers
  are (`state.pro` in the room's index), so a room opened again shows the price as it was left.
- *The engine is not touched.* `priced`, `priceLines`, `asking`, `estimate`, `floorRate` and the tables
  are letter for letter what they were, and the lock holds. `renderPrice` and `renderAsk`, which are
  not part of the engine, ask `proHook` first. A page from before V54 loads no `pro.js`, and the new
  `account.js` carries a room's `state.pro` along untouched. The new column was also checked on
  PostgreSQL 16 with a database made by the V53 code.

**Notices by email (V53).** `ai_beta/mail.py` (sending), `ai_beta/notices.py` (the words) and the hooks in
`ai_beta/match.py`, with checks in `tests/test_notices.py`. On when `EMAIL_KEY` and `EMAIL_FROM` are set
(the same two that turn on sign-in by email code); with them unset nothing is sent and everything works.

- *Who is told what.* When a request is made: the customer, if they gave an email, that it is in, with
  their own link; each pro picked who is one of the owner's and asked for alerts by email, their job
  link; the owner, if a pro from Google's list was picked, that there is outreach to do. When a pro
  answers: the customer (the first reply, and a changed answer or price, three emails at most about one
  pro; `picks.mailed` counts them). When a pro is chosen: that pro, if they asked for alerts.
- *What no notice carries.* No phone number, email address or street address. A pro is told the
  customer's first name and town, as on the job page; how to reach the customer stays on that page,
  after they are chosen. The price from the app is called an estimate. A pro from Google's list is
  never written to and never named (only the place ID is kept): "one of the painters you picked".
  Every word that a person typed is escaped in the HTML, and the one link is the app's own.
- *Never in the way.* Notices are built inside the request's database work and sent after it, in the
  background (`mail.send_all`). One that cannot be sent is logged, without its address or its words,
  and changes nothing for the person. One address is told "your request is in" five times a day at
  most; a request past that is made all the same.
- *Settings.* `SITE_URL` (default `https://huequote.com`) is where the links point. `OWNER_EMAIL` is
  where the owner is told of outreach: unset, the address in `EMAIL_FROM`; `off`, nowhere.
- *The pages.* The contact step says what an email is for and, signed in, fills in the account's
  address (to keep or to clear). The request's page says replies are emailed too, when they are.
- *The checks.* No email leaves a test: `tests/conftest.py` collects what would have been sent, for
  every check. Also run on PostgreSQL 16 with a database made by the V52 code (the new column is
  added; a V52 request answered on V53 tells its customer).

**Replies inside the project, in My projects (V52).** `ai_beta/accounts.py` and `account.js`, with checks
in `tests/test_my_requests.py` and the walk-through `ROOMS=send` in `tests/browser_rooms.py`.

- *What the account is told.* `GET /api/account/me` and signing in answer with `requests` beside
  `projects`: every request of this account that is open or has a pro chosen, newest first (at most
  40). For each: its link, its project, its state, the kind of pro, when it was sent and runs out,
  the rooms that went, the estimate, and for each pro picked the name (one of the owner's pros), the
  answer, the price, the note and whether that one was chosen. No phone, email or address is in it. A
  pro from Google's list has no name in it: nothing is looked up from Google for this list; the
  request's own page does that, with Google's attribution. A request that ran out or was withdrawn is
  not listed.
- *My projects.* Under each project, as wide as the list: a card for each of its requests. Its title
  says where it stands ("Sent to 2 painters", "1 of 2 painters replied", "You chose …"), then each
  reply so far, then the way on to the request's own page ("Compare and choose", "See how to reach
  them"), which opens in a tab of its own so a room that is open stays as it is. Comparing, choosing
  and withdrawing stay on that page. A request whose project was deleted, or that was sent from a room
  in no project, is listed after the projects. While a reply waits for a choice there is a dot on the
  account button, and the way to My projects inside a room says "My projects · 1 reply". The list is
  read again each time My projects opens.
- *A one-room request.* It is still sent the way it always was, byte for byte, with no account in it.
  Right after, if the customer is signed in, the page ties it to the account by its own link, with the
  room it came from (`POST /api/account/requests`, through `sentHook` in the page): whoever holds
  that link can already read the request, choose and withdraw. It lands in that room's project, or in
  the account alone when the room is in none. Another account cannot take a request that is tied.
- Nothing of the engine is changed and the lock holds. A V51 page with the new `account.js` shows no
  requests (it has no place for them) and ties nothing; everything else works as it did. The checks in
  `tests/test_my_requests.py` were also run on PostgreSQL 16.

**One price for the project (V48).** The second of three passes on rooms in a project. (The third, one request
to pros for the whole project, is V51, above.)

- *Asked once for the job:* who buys the paint, and whether stairs get the new floor. Their answers are kept
  with the project (`projects.job`, a new column the server adds to an older database by itself) and worked
  into each room's own answers (`effective()`), so a room does not ask them again. *Asked for each room:* the
  old floor, and who moves the furniture.
- *The stairs are counted once,* with the room where they were said (`job.stairsRoom`); every other room has
  none. If that room is removed, or no longer gets a floor, they are asked about again where a floor is priced.
  "Change my answers" in another room can move them there.
- *On the way to a price, a question that already has an answer is not shown* (`askNext()`); "Change my
  answers" still goes through them all.
- *The price screen* shows the open room's price as before, then every room of the project with what it could
  cost and the total (`#projPrice`, filled by `projectPrice()` in `account.js` through `priceHook`). A room
  with an open question says "Not priced yet", one with no changes "Nothing picked yet", and the total is
  then "so far". A room's line opens that room, on its price.
- *A room that is not open is priced by the page's own `priced()`,* unchanged and under lock: what is kept of
  that room (its colors, floor, size, answers, and which surfaces its picture has) stands in for the open
  room's for the length of one call and is put back (`priceOf()`). So a room's line and that room's own price
  screen always agree; the walk-through checks this to the dollar. A change to a job answer in one room
  therefore changes every room's line at once.
- Nothing of the engine is changed and the lock holds. Checked on PostgreSQL 16 with a project kept by the V47
  code.

**The list of pros is a pop-up, and a project can be started from My projects (V50).** Two changes to
how things are laid out, none to what is asked of the server.

- After the zip code, the list of pros opens in a pop-up in the place the zip code's was (`#proPop`,
  the same top-anchored `.pop.top`), on phones and on wide screens. It is as tall as the screen
  allows and scrolls inside, with "Continue with N" always at its foot. It used to be a card further
  down the price screen that the page scrolled to. Closing it (the ×, a tap on the dimmed page,
  Escape) keeps what was picked; "Get this confirmed…" under the price brings it back as it was left.
  The steps follow one another in place: zip code, list, "Where should a reply go?". Putting the
  reply form away comes back to the list; "Change" on the list goes to the zip code, and putting
  that away without a new one comes back to the list too. The request for the list, how a pro is
  picked and what is sent are unchanged.
- My projects has a "+ New project" button above the list. It opens the pop-up a room is added with,
  under the title "New project": a name and a photo for the first room, the same yes to the photo
  being processed, and the access code while the preview is private. The room it opens starts a
  project of its own ("My project, <date>", renamed in the list) and is kept from the start. A room
  that is on the screen is saved first: in its project if it has one, as a project of its own if it
  has not, so starting another loses nothing. With no room open (at the door) nothing is saved
  first. The limit of 60 projects is said before a photo is read. A photo that cannot be read brings
  the pop-up back with the reason and makes nothing.

Both are walked through in a browser: the pop-up in `tests/browser_lab.py` (phone and computer), the new
project in `tests/browser_rooms.py`, run with `ROOMS=fresh` on a server just started. The engine is not
touched and the lock holds.

**The zip code in a pop-up (V47).** On a phone the zip code box sat under the price, where the keyboard
covered it. It is now a pop-up at the top of the screen (`#zipPop`, class `pop top`): the keyboard comes up
under it, so the box and its button stay in sight, and it opens ready to type in with a number pad. The list it
finds is the card under the price as before, with "Zip 08520 · Change" to ask again. A zip code given earlier
in the visit is used again without asking (another room, or a look that now needs another kind of pro). The
request for the list is the one it always was. The pop-up for renaming a room moved to the top for the same
reason; adding a room is still a sheet from the bottom. Also: a room opened again from My projects or the row
lets its photo be gone back to at once (its outlines are in hand, so there is no wait for them to be packed
again).

**Rooms in a project (V46).** A project holds the rooms of one job, up to ten. `ai_beta/accounts.py`
(tables `rooms` and `room_parts`) and `account.js`, with checks in `tests/test_accounts.py` and a walk-through
in `tests/browser_rooms.py`. This was the first of three passes; one price for the project (V48) and one
request to pros for it (V51) followed.

- *The row of rooms.* The rooms of the open room's project by name: in the top bar on a wide screen
  (`#roomTabs`), first in the panel on a phone or an upright tablet (`#roomRow`). The dark one is open; a tap
  on another opens it; a tap on the dark one renames or removes it; the last one adds a room. It shows only
  while the room is being changed (not on the price), and not for the sample room.
- *Adding a room* takes an account (the sign-in says so, then carries on). The pop-up asks for a name and a
  photo, with the same yes to the photo being processed as the first screen (they follow each other), and
  the access code only if none is typed yet. The photo is made by the page's own `photoOf()` and read by
  the request the first screen sends (`callWhenFree('segment', { photo })`); that is the only thing the
  script asks of the AI. Under free use it counts as a room opened, and at the limit the tap says so.
- *Nothing is paid for twice.* Before a room gives way to another, what the AI is still doing for it (its
  furniture-free picture, its size) is let finish and the room is kept whole; the server runs one such
  request at a time anyway, so the new photo could not be read sooner. Going back to a room asks the AI for
  nothing: it is read from its kept parts (held in the page for the last three rooms, so it is quick).
- *A kept room saves itself:* when it has changed, at most every 15 seconds, and before it is left by the
  row or by Back. Save this room is still there. `mark()` is the one line of text that says whether it has
  changed. A picture the server already holds stays in the room's index whether or not it was fetched
  again in this visit.
- *Furniture that was moved and not made real is kept now*, with resizing, flipping, copies, 3D turns and
  removals: `furnished()` writes where each piece is into the index and `refurnish()` hands it to
  `restore()`. On the photo it comes back to the pixel. For an AI picture the room under the furniture is
  kept too (the part called `stage`, as a JPEG at 95, so it differs by a hair). Each room's price answers
  are kept as well.
- *Older saved rooms.* Before V46 a project was one room and held its parts itself (`project_parts`). The
  first time its owner comes back, `adopt()` gives it a room called Room 1 and moves the parts under it;
  nothing is rewritten. The old addresses (`/projects/<id>/parts/<name>`) still work and mean the
  project's first room, for a page a browser still holds. Both were run against PostgreSQL 16 with a room
  saved by the V45 code.
- *The project's picture and summary* in My projects are its first room's. My projects lists a project's
  rooms by name; each opens that room.
- Limits: 10 rooms to a project, 16 parts to a room (14 before V51; two more for the pictures a request goes out with), 150 MB to an account (all its rooms together).
- Routes: `POST /api/account/projects/<id>/rooms`, `POST /api/account/rooms/<id>` (name, summary, picture),
  `POST /api/account/rooms/<id>/delete` (not the last room), `POST|GET /api/account/rooms/<id>/parts/<name>`.
- The engine is not touched: the lock holds. `takeFile()` now makes its picture through `photoOf()`, the
  same lines moved into a function of their own.

**Free use in place of the access code (V45).** `ai_beta/allow.py`, with checks in `tests/test_allow.py` and a
walk-through in `tests/browser_free.py` (run the local server with `FREE_USE=on`).

- *Off until the owner turns it on.* With `FREE_USE=on` in Railway (and the database there to count in),
  a room can be made without the access code. Without it, everything is as before. `/healthz` reports `free`.
- *Three kinds of caller*, told apart by the `Authorization` header the page has always sent: the access
  code (the owner or a tester: no limit but the day's budget); a signed-in account (the code box carries
  its session); anyone else (a visitor, counted by network address).
- *The amounts are settings:* `FREE_ROOMS_VISITOR` (1), `FREE_PICTURES_VISITOR` (1), `FREE_ROOMS_ACCOUNT` (3),
  `FREE_PICTURES_ACCOUNT` (3). A new account starts from what was used at that address as a visitor, so
  signing in adds to the allowance and does not start it over.
- *What is counted* is what a person sees: rooms opened and AI pictures made, and only when the request
  succeeds. The follow-up requests behind a room (the furniture-free picture, the size) and behind an AI
  picture (its outlines, its furniture-free picture) go by tickets, so they are not counted twice and
  cannot be asked for on their own. Colors, floors, the price, looking up pros and sending to them are
  not counted. The older page's routes (`/api/retouch` and the rest) stay behind the access code.
- *At a limit* the server answers 402 with a sentence the page shows as it is; for a visitor it says how
  many more signing in gives, and the sign-in opens. There is nothing to buy yet: an account at its limit
  is told paid packs are coming.
- `BETA_DAILY_CALLS` still stands over everything, and is the backstop if someone gets round the count
  (for instance by changing network address).
- Routes: `GET /api/account/allowance` (what this caller has used), `GET /api/match/admin/free` (the owner page's line).

**Opening a saved room again (V44).** Save now keeps the whole room, and My projects has an Open button
that brings it back exactly as it was, on any visit, without one request to the AI.

- *What is kept*, as parts under the project (`project_parts`, squeezed, given back only to their owner,
  at most 12 parts to a room and 150 MB to an account): the photo and each AI picture of the visit with their
  outlines, exactly as the Versions list already holds them (`pack()`); the furniture-free picture
  (`S.raw.empty`); and an index: which picture was the room, the colors and floor waiting on it, the room's
  size for the price, and a small picture of each version. The first photo and the last eight AI pictures
  are kept. Saving again sends only what is new.
- *Opening* (`openSaved` in `account.js`) goes through the page's own doors and changes none of them:
  `openRoom(seg, false, saved)` (its new third argument hands over the kept furniture-free picture and
  size, so `emptyRoom` and `sizeRoom` have nothing to ask the AI), `goVersion` for the picture that was the
  room, and `restore` for what was waiting on it. The other pictures arrive in the background.
- *Not kept:* furniture that was moved or taken out but not made real, and the list of things to undo.
- *The access code* is still needed for new AI pictures and for sending to pros in a room opened on a new
  visit; My projects asks for it then (it goes into the page's usual box and is not saved).
- Routes: `POST|GET /api/account/projects/<id>/parts/<name>`.

**Accounts, the screens (V43).** `account.js`, loaded after the page's own script, with a walk-through in
`tests/browser_account.py`. It shows only when `/api/account/config` says sign-in is connected.

- *Sign in* sits in the top bar and becomes the person's first name. The pop-up (`#acctPop`) holds Google's
  button; a new account is asked once whether it is for a home or a business; after that it is My projects.
- *Save this room* (at the end of the strip under the photo on a wide screen, on the Versions tab on a phone)
  saves a small picture of the room as it stands, the changes in words and, at the price step, the range.
  Saving the same room again in one visit brings the same project up to date. Signed out, Save asks for the
  sign-in and then saves by itself.
- *My projects* lists what is saved: a name (changed by typing over it), delete with two taps, sign out, and
  delete my account (by typing the email address).
- The session is kept in the browser (`localStorage`, `hqAccount`) and sent in `X-Account`. The script reads
  the room (`draw`, `tags`, `priced`) and never changes it.
- The server's `Referrer-Policy` is now `strict-origin-when-cross-origin` (the site's name and nothing more),
  because Google sign-in checks which site is asking. Signing in by emailed code has no screen yet; it
  comes when an email service is connected.

**Accounts, the server side (V42).** `ai_beta/accounts.py`, with its own checks in `tests/test_accounts.py`.
Nothing in the app shows it yet; the screens come next.

- *Who a person is.* No passwords. A person shows an email address is theirs with Google (the page hands the
  server Google's signed note, and Google's own library checks it: the signature, that it was made for this
  app, its date and its issuer), or with a six-digit code emailed to them (ten minutes, one use, five wrong
  tries, three codes per address in ten minutes). Either way they get a session: a long random token the
  page sends back in the `X-Account` header. Only a hash of it is stored. A session lasts sixty days from its
  last use.
- *An account has a kind*, `home` or `pro`, from its first day.
- *Projects.* A name, a small picture and a short summary of the look, kept under the account; changed and
  deleted only by their owner. (The whole room, to open again, comes with the next pass.)
- *Routes.* `GET /api/account/config`, `POST /api/account/google`, `POST /api/account/code`,
  `POST /api/account/code/check`, `GET|POST /api/account/me`, `POST /api/account/signout`,
  `POST /api/account/delete`, `POST /api/account/projects`, `POST /api/account/projects/<id>`,
  `POST /api/account/projects/<id>/delete`.
- *Switches.* Accounts use the database that matching already uses (`DATABASE_URL`). Google sign-in is on
  when `GOOGLE_CLIENT_ID` is set; email sign-in when `EMAIL_KEY` and `EMAIL_FROM` are set (the email goes
  through Resend, which only sends from a domain you own). `/healthz` reports both under `accounts`.

**Slimmer main buttons on a phone (V41).** Under 700px wide, Make it real and See my price are 44px tall
instead of 54, and exactly as wide as before. Anywhere wider they are unchanged.

**Where a reply should go is a pop-up (V40).** The contact details used to open at the foot of the list of
pros, where they had to be scrolled to. Now the list ends in one button, kept in sight at the foot of the list
(`#pickGo`, sticky), that opens them as a pop-up (`#contactPop`): a sheet from the bottom on a phone, a box in
the middle on anything wider. The boxes, the words, the privacy lines and what is sent are unchanged. ×, Esc
or a tap on the dimmed page puts it away and keeps what was typed. On a phone the changes that are waiting
are no longer listed under the typing box on Ask (`#tagList` is hidden under 700px): the count on Make it
real says how many, and Undo or the part's own "As it is" takes one back. A tablet and a computer keep the list.

**With a mouse, and the questions beside the room (V39).** With a mouse (`(hover:hover) and (pointer:fine)`,
never on a touch screen) what a click would pick lights up under the pointer first: a soft white edge over a
wall, the ceiling, the trim, a door or the floor (`hoverOf()`, half size, kept per part), a thin frame round
a piece of furniture, and the pointer changes to say what the click will do. It is drawn only in
`draw(x, true)`; the plain drawing, which the lock compares, never shows it. On a wide screen the questions
before the price are no longer a box over the middle of the page: `#askCard` takes the panel's place, with
nothing dimmed, so the room stays in sight beside each question and then beside the price. The arrow on the
photo closes the questions. See my photo already had its line to drag; over it the pointer now shows that.

**Passing messages pop up on the photo (V37).** Nothing is written under the photo. Anything the
app has to say for a moment slides up as one dark pop-up on the photo, over the row of small
buttons, and goes by itself after a few seconds (3.5 to 7, by its length); a tap puts it away
sooner, and so does any change to the room. That covers:
- as the room opens: "Tap a wall or the floor to change it. Furniture will be ready to move in
  about a minute." (in the sample room, where furniture is ready at once: "Tap a wall, the floor
  or a piece of furniture to change it.");
- when the furniture-free picture is in: "Furniture is ready to move.";
- a try at moving a thing before that, the second tap Back asks for, going back to a version,
  "This is your room now" after Make it real, and the rest of what `flash()` says.

The message itself is kept in a hidden element (`#flashMsg`) that the room clears on every
change, as before; the pop-up (`#toast`) follows it. Errors that need reading (a failed Make it
real, a version that will not open) stay where they are, beside what they are about.

Three tabs at the very bottom, one at a time; with a mouse the photo is on the left and all three
are on the page at once:
- **Colors & floor.** *Paint*: a tile for each part that was found (Walls, Ceiling, Trim, Doors)
  showing the color it has, or its own color from the photo while it is unpainted. The walls are
  painted together by default; tapping one wall in the photo (or its chip under the tiles) paints
  just that one, and the Walls tile splits to show both colors. Then the row of colors, which
  ends in "All 1,610", the whole library. *Floor*, always showing under it: the floor type, that
  type's floors, and "More" (the options and the direction).
- **Ask.** A box to type in and example requests. No send arrow: Return adds what was typed to the
  changes that are waiting (typed colors, floors and removals still happen on the spot), and
  "Make it real" is the only button that sends, for typed requests and for color and floor
  changes together. Words still in the box when it is tapped go too. The waiting changes are
  listed here, each with an ×, and what was asked stays listed with the picture it made.
- **Versions.** The customer's photo and every picture made real in this visit, as thumbnails. A
  tap makes that picture the room again, as it was when it was new, and Undo goes back to where
  they were. At the foot, the owner's time and cost.

Above the tabs: "See my price", the main button, and beside it "Make it real", outlined, shown
when a change is waiting and always on Ask.

*Where the versions are kept.* In the page's memory, for this visit only: nothing is saved on the
phone or the server, and a reload starts over. The page holds four pictures whole at a time, as
before (`trim()`), so a phone does not run out of memory. For an older one Versions keeps the
photo and its outlines (two small pictures, `pack()`), and reads it again when it is tapped
(`readPicture()`, no AI call): it comes back exactly as it was. The first photo's emptied room,
paid for once, is put back with it; an older AI picture is emptied again only if a thing is then
moved or removed in it. A picture the AI made that could not be read back is listed too, to look
at.

**Making it real.** "Make it real" opens a screen of
its own while it works: the picture being redrawn with a light passing over it, a bar, and the
two things being done, each explained in a sentence and ticked off as it finishes: redrawing the
room as one real photo (`/api/lab/finish`), then reading the new photo so it can be changed
further (`/api/segment`). The bar is an estimate: it moves toward the end of the step it is in
and waits there. The screen also lists what is going into the photo and says that it stays their
room, that it is an AI picture, and that Undo takes them back.

Then the room:

1. **The room opens fast.** As soon as walls, floor and things are found, the room is shown on
   the customer's own photo and floors and colors work. Two things carry on in the background:
   "empty the room" (so things can be moved or removed without leaving a ghost; 23 units) and
   the room scan (size for a price; 8 units).
2. **Tap a part, pick a color.** A tap on a wall, the ceiling, the trim or a door in the photo
   picks it in Colors & floor and puts a line around it until a color is chosen (a line only,
   no tint, so the color reads true); a tap on the floor brings up the Floor section. "All
   walls" replaces single-wall choices.
3. **Walls keep their numbers.** The emptied room is a new picture and its walls come back
   numbered afresh; they are matched to the photo's walls by overlap, so "Wall 2" is the same
   wall whether or not something has been moved or removed.
4. **A floor library, with no AI.** Four materials, each with its own looks and options, all
   drawn by the page in the room's own perspective (a horizon worked out from the floor and
   ceiling lines) and under the room's own light:
   - Hardwood: twelve tones; narrow, standard or wide planks; straight or herringbone.
   - Vinyl plank: the same wood looks plus four stone looks, at a lower price.
   - Tile: eight looks; 12 × 12, 12 × 24 or 24 × 24; grid, brick or diagonal; matching, light
     or dark grout.
   - Carpet: twelve colors; plush or loop.
   Boards are aimed along the longer wall automatically. An option is a change like any other
   (it can be undone), and a look with its options can be typed ("walnut floor herringbone wide
   plank"). Every analysis also returns a `floor` outline for this.
   **How a floor is made to sit in the photo** (all in `index.html`, no AI, nothing downloaded):
   - *The surface* (`floorRGB`). Each board has its own tone and its own grain, with arches on the
     boards cut near the middle of the log; tile has a face of its own per tile (stone, veined
     marble, cloudy concrete, cleft slate, clay with darker rims); carpet has pile and soft
     drifts. Everything finer than one pixel of the picture is smoothed away the way a camera
     would, so far boards fade into one tone instead of flickering, and seams stay hair lines.
   - *The room's light* (`floorLight`). The old floor is looked at from straight above, in
     squares a tenth of a foot wide. The middle value of each two-foot patch is the light:
     boards and grout lines are too small to move it, a shadow is big enough to. Smaller
     shadows (the dark strip where a sofa meets the floor) are added back where the floor is
     clearly darker than its patch and wider than a seam. So shadows and the bright patch by
     a window carry over, and the old floor's pattern does not show through the new one.
   - *Shine.* Wood, vinyl and tile take window glare from the old floor and a faint, blurred
     mirror image of what stands above them (in the walls' new colors), stronger far off where
     the floor is seen at a low angle. Carpet takes neither.
   - *The edge.* The outline is only right to a few pixels, which used to leave a rim of old
     floor around furniture. Near the edge each pixel is weighed by its color, old floor or
     the thing beside it, up to six pixels outside the outline and only where the two differ
     enough to tell. A soft shadow is added where a wall or a thing meets the floor.
   - The light's color is read off the ceiling and trim, so a gray floor in warm light is a
     warm gray. The laid floor is kept until the floor, its direction or the picture changes,
     so a new wall color does not lay it again.
   It is still a drawing laid over a photo: it does not know what is under a rug, and its
   surfaces are drawn, not photographs of real products. "Make it real" redraws the lot.
   **Floor price.** Area from the room scan times an installed rate per square foot, low to
   high (`FLOOR_RATES` and `floorRate()` in `index.html`): hardwood $8 to $15, vinyl plank $5 to
   $10, tile $10 to $20, carpet $3 to $8. Wide hardwood adds $3 to $5, herringbone multiplies
   by 1.45 (1.3 for vinyl), 12 × 24 tile adds $1 to $2, 24 × 24 adds $3 to $6, diagonal tile
   adds $1 to $3. The look itself does not change the price. These are typical U.S. figures
   from published cost guides read in December 2026, not local quotes: replace them with real
   rates when they are known.
5. **Things: tap to pick, tap more to add.** Each picked thing carries an × that removes just
   that one; a bar under the picture has Remove (all of them, as one step), Select all and
   Clear, with resize, flip, copy and 3D under More. Dragging one moves every picked thing.
   A removal asked for before the emptied room is ready is carried out the moment it is.
6. **Say anything.** Floors, the listed colors and removals of things the page knows happen on
   the spot. Anything else waits with the other changes and goes to the AI, in the customer's
   words, when they tap "Make it real".
7. **Make it real, and keep going** (`/api/lab/finish`, `ai_beta/lab.py`). The AI redraws the
   room with every change in it (7 units). The page then reads that picture like a new photo
   (the ordinary analysis, about 16 units) and it becomes the room, so the next change builds
   on it. With nothing arranged by hand, the step is a plain edit in the customer's words.
   The emptied room for an AI picture is made only when a thing is first moved or removed.
8. **Undo and Redo.** Every change can be stepped back and forward again, including an AI
   redraw (no second render is needed to go forward). The last four pictures are kept.
9. **Turn one thing into 3D** (`/api/lab/3d`): Fal's SAM 3D Objects rebuilds the thing as a 3D
   model, shown in a viewer that can be turned. "Use this angle" puts that view back in the
   room. 2 units.
10. **Compare and share.** "See my photo" is a before/after slider against the original photo;
    a Share button (an AI picture carries an "AI preview" strip); and every AI picture of the
    visit kept in Versions.
11. **Price at the end.** No price shows while the room is being changed. "See my price" (next
    to "Make it real", on once a color or a floor is chosen) asks the few things a photo cannot
    tell, only the ones that fit: who buys the paint (with paint), for a floor whether an old
    floor comes out and whether stairs are covered too, and who moves the furniture. The
    questions are a screen of their own on a phone (a panel on a desktop), one at a time: a
    label says whether the question is about painting, flooring or both, the answers are big
    cards, a tap keeps the answer and moves on, and the last one leads straight to the price.
    Answers are remembered, so "See my price" goes straight to the price the next time. Then
    the price shows line by line with a total. Painting uses the same math as the customer page
    (`estimate.js`, shared by both pages) with the room scan's size and whichever of walls,
    ceiling, trim and doors got a color; the furniture and paint answers go into that math.
    Flooring uses the rates under the floor library above, plus:
    - taking out the old floor, per square foot: carpet $0.70 to $1.60, wood or vinyl $1 to $3,
      tile $2 to $5;
    - stairs in the same material, per step (13 steps a flight): carpet $15 to $55, vinyl plank
      $55 to $180, hardwood $100 to $250. Tile stairs show "On site";
    - moving furniture for a floor-only job: $50 to $150 a room. With paint it is already in
      the painter's line.
    These are typical U.S. figures from published cost guides, not local quotes. "Change my
    answers" and "Back to the room" lead back; the picture cannot be changed from the questions
    or the price. From the price the look can go to local pros of the trade it needs (painters
    for paint, flooring companies for a floor, general contractors for both; see "Three trades"
    above) with the same zip, pick and contact steps and rules as the customer page. If the look
    changes to need another trade, the list is asked for again. The job file carries the picture
    (marked as an AI picture when it is one), each color with its place, who moves furniture and
    who buys paint, and the estimate line by line (`lines`, `preview`).

12. **Our own color library** (`palette.js`, 1,610 colors), in fourteen batches (families) of
    strips, seven steps each from light to dark, like a fan deck. A tap on a shade paints the
    picked part. Two things can show under the color row (V36):
    - *Seven shades.* A tap on any color in the row paints with that color and shows under the
      row the seven shades that go with it: the one strip its closest library shade sits on
      (Navy shows Blueberry, Greige shows Wheat). Only those seven. On a phone the page moves
      up just enough to show them.
    - *The library.* "All 1,610" opens it, at the batch of the strip that was showing. The
      batches are fourteen plain dots in two even rows of seven, on the same columns as the
      shades, with the name of the one that is showing under them ("Blues · 105 colors").
      "Fewer colors" puts it all away.

    There is no search box (V34); any color at all is still under "Custom", colors used lately
    come first in the row, and a name typed on Ask works too ("wall 1 merlot 6").
    The palette is made by `tools/make_palette.py` from a grid in the
    OKLCH color space, with whites and neutrals given the most strips and neighbouring strips
    staggered in lightness so any paint-like color has one of ours close by. It is **not taken
    from any paint company's list**, and the names are our own (one word per strip plus the
    step). Never rename or reorder strips once customers have used them; add new ones. The
    painter's job file shows each color with its code, red-green-blue values and light
    reflectance (LRV), and says to match the nearest real paint and confirm with a sample.

The page is written the way a customer would see it: no costs or timings in view. What each step
took and cost is kept in a closed "For the owner" section at the bottom. Nothing from the lab is
stored on the server except a request the customer chooses to send to painters. The 3D viewer is
Google's `<model-viewer>` 4.4.0 (Apache 2.0), kept in `vendor/model-viewer/` so no code is loaded
from an outside site.

Known limits: one photo at a time; the floor's perspective assumes a level camera at about
5 ft; only what the analysis finds can be picked by tapping (a window or a light is changed by
typing instead), and a photo in which it finds one wall has no single walls to pick; a render
redraws the whole photo, so it can change things nobody asked for, and each render builds on
the last, so several in a row can drift from the real room; a render plus reading it back costs
about 23 units against the daily limit; a 3D view used in the room is lit neutrally until
"Make it real" relights it.

## Settings (Railway variables)

| Variable | Default | What it does |
| --- | --- | --- |
| `BETA_ACCESS_TOKEN` | none | Access code testers type in. At least 24 characters. |
| `FAL_KEY` / `OPENAI_API_KEY` | none | Provider keys. |
| `OPENAI_IMAGE_MODEL` | `gpt-image-2.6-sunburst` | Touch-up model. Falls back to `gpt-image-2.6-flare` if refused. |
| `OPENAI_IMAGE_QUALITY` | `high` | Touch-up quality. |
| `OPENAI_EDIT_MODEL` | `gpt-image-2.6-flare` | Model that redraws the area behind a removed object. |
| `OPENAI_EDIT_QUALITY` | `high` | Quality for those removals. |
| `OPENAI_REMOVE_MODEL` | same as `OPENAI_IMAGE_MODEL` | Model that redraws the whole photo when furniture is removed. |
| `DATABASE_URL` | none | PostgreSQL connection for painter matching. On Railway: `${{Postgres.DATABASE_URL}}`. Without it, matching is off and the rest of the app works as before. |
| `ADMIN_PASSWORD` | none | Owner password for `admin.html`, at least 12 characters. Without it the owner page is off. |
| `OPENAI_FINISH_MODEL` | same as `OPENAI_IMAGE_MODEL` | Image model for the lab's "Make it real". |
| `GOOGLE_PLACES_KEY` | none | Google Cloud API key restricted to Places API (New). Without it there is no Google list. |
| `GOOGLE_DAILY_LOOKUPS` | `150` | Most calls to Google in a day (resets at midnight UTC and on each deploy). |
| `OPENAI_SCAN_MODEL` | `gpt-6.3-astra` | Vision model for the room scan. Falls back to `gpt-6-astra` if the key cannot use it. |
| `FURNITURE_REMOVAL` | `whole` | `whole` redraws the whole photo for furniture. `patch` goes back to patching the spot, as before V13. |
| `MASK_CLEANUP` | `on` | Set to `off` to get the plain V8 outlines back without a redeploy. |
| `STRIPE_KEY` | none | V58: a Stripe **test** key from a sandbox (`sk_test_…`). With it and `FREE_USE=on`, an account that has used its free rooms or AI pictures can buy a pack, with test money only. Any other key is refused. Without it nothing about buying shows. |
| `BETA_DAILY_CALLS` | `300` | Daily budget, about one cent per unit; `/healthz` shows the value in use. One photo uses 23 (7 touch-up, 16 detection). The room scan uses 8 per room. Patching a flat thing uses 9 (10 when it was typed by name). Removing furniture uses 23, the same as a new photo. |

The clean-up needs roughly 350 MB of memory while a photo is being analyzed.

## Testing without keys or cost

```
pip install -r ai_beta/requirements.txt pytest
python -m pytest tests -q          # 102 checks: 41 on a test room with known outlines, 15 on matching and trades, 6 on the room scan, 19 on the Google list and outreach, 8 on the visualizer, the look and the room screen, 11 on the sample room, 2 on the color palette
python tools/make_palette.py       # rebuilds palette.js; --check fails if the file is not what the script makes
python tests/run_local.py          # whole app on http://localhost:8765 with stand-in AI
python tests/browser_flow.py       # optional: taps through the earlier paint-only flow at phone size (needs playwright + Chrome)
python tests/browser_match.py      # optional: owner, customer and two painters through the matching loop
python tests/browser_google.py     # optional: the Google list, the outreach list and a painter joining
python tests/browser_lab.py        # optional: the main page on a phone and with a mouse (the door, the wait and its tour, the controls on the photo, the three tabs, paint tiles and colors, the color library, floors, picking several things, undo and redo, Ask and Make it real, Versions and going back to a picture, the price, pros by trade, the sample room)
python tests/browser_lock.py       # optional: the lock. The same fixed run as tests/lock.json (recorded on V31) on the page as it is now; any difference in the engine's text, a picture or a message fails
python tests/browser_floor.py      # optional: how a new floor sits in a photo: a second test room (tests/floor_scene.py) with a patterned old floor, shadows and glare; checks that shadows stay, the old pattern is gone, no rim of old floor is left, and nothing else changes
```

The stand-ins only know the built-in test room (`tests/room.jpg`, written on start). They prove the
plumbing and the outline clean-up; they say nothing about how the real AI services behave on a
real photo.

## Known limits

- White trim on a white wall has no color difference to go on. The clean-up finds it only when the
  baseboard's top edge is clearly visible; otherwise it depends on the detector.
- On white or gray walls a hard-edged strip of sunlight running along a window or door casing can
  be mistaken for trim and left unpainted.
- Wall names (left, right) apply to one photo. The same wall is not matched across photos.
- The price comes from the customer's answers. Nothing is measured from the photos yet.
- Sending a job to a painter is not connected. The price screen saves a job file instead.
- Removals are capped at three per photo by the page only; the server's limit is the daily budget.
- A whole-photo redraw is the model's picture of the room, not the customer's pixels: small details
  away from the removed pieces can shift, and each further redraw adds to that.
- After a removal the wall is evened out, but the floor is not: a shadow or an off-tone patch can
  stay on the floor where a piece stood.
- Wall evening goes by the untouched part of the same wall. A wall that was almost entirely
  hidden by the removed piece has nothing to go by and is left as the AI drew it.
- Things on furniture are found by where they are, not by what they are. A thing that does not
  touch the piece, or a picture standing on it, stays; so does anything the service read as a
  window. Type its name ("remove the tv") to take one thing by itself.
