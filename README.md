# Paint Studio (painting-engine)

A room photo goes in, the walls come out repaintable. One web page (`index.html`) plus a small
Python backend (`ai_beta/`) that talks to two AI services.

## Pages

- `index.html` is the customer flow, one screen at a time: start, photos, AI at work, colors,
  questions, price. On the colors screen a customer can tap things in the photo to remove or keep
  them (tapping adds to a selection, and one Remove takes them all in a single edit), use a
  suggestion button, or type a request such as "remove the blinds". A tapped wall (or
  ceiling, trim, doors) is outlined on the photo until another one is picked or a color is chosen. The contractor view is its own screen at `#contractor`, out of the customer's
  path. Contractor rates are saved in the browser and drive the customer's price on that device.
- `classic.html` is the earlier single-page tester layout, kept as it was: manual outlines, the
  hand-drawn sample room, project import, touch-up-only test, connection check.

Both pages talk to the same backend. The price arithmetic in `index.html` is the same as the
classic page's calculator.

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
| `FURNITURE_REMOVAL` | `whole` | `whole` redraws the whole photo for furniture. `patch` goes back to patching the spot, as before V13. |
| `MASK_CLEANUP` | `on` | Set to `off` to get the plain V8 outlines back without a redeploy. |
| `BETA_DAILY_CALLS` | `300` | Daily budget, about one cent per unit; `/healthz` shows the value in use. One photo uses 23 (7 touch-up, 16 detection). Patching a flat thing uses 9 (10 when it was typed by name). Removing furniture uses 23, the same as a new photo. |

The clean-up needs roughly 350 MB of memory while a photo is being analyzed.

## Testing without keys or cost

```
pip install -r ai_beta/requirements.txt pytest
python -m pytest tests -q          # 41 checks against a test room with known outlines
python tests/run_local.py          # whole app on http://localhost:8765 with stand-in AI
python tests/browser_flow.py       # optional: taps through the flow at phone size (needs playwright + Chrome)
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
