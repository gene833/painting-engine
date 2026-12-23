# Paint Studio (painting-engine)

A room photo goes in, the walls come out repaintable. One web page (`index.html`) plus a small
Python backend (`ai_beta/`) that talks to two AI services.

## Pages

- `index.html` is the customer flow, one screen at a time: start, photos, AI at work, colors,
  questions, price. The contractor view is its own screen at `#contractor`, out of the customer's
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
   picture frame, curtain, electrical outlet.
3. **Clean up the outlines** (`ai_beta/refine.py`, runs on the server, no AI call):
   - closes thin gaps between two surfaces
   - takes trim and cover plates the detector missed back out of the walls
   - turns nearly straight edges into straight lines, placed on the real edge in the photo
   - moves outlines the last few pixels onto the photo's own edges
   - sends soft, anti-aliased edges to the browser
4. **Recolor in the browser.** Colors switch instantly with no further AI calls.

## Settings (Railway variables)

| Variable | Default | What it does |
| --- | --- | --- |
| `BETA_ACCESS_TOKEN` | none | Access code testers type in. At least 24 characters. |
| `FAL_KEY` / `OPENAI_API_KEY` | none | Provider keys. |
| `OPENAI_IMAGE_MODEL` | `gpt-image-2.6-sunburst` | Touch-up model. Falls back to `gpt-image-2.6-flare` if refused. |
| `OPENAI_IMAGE_QUALITY` | `high` | Touch-up quality. |
| `MASK_CLEANUP` | `on` | Set to `off` to get the plain V8 outlines back without a redeploy. |
| `BETA_DAILY_CALLS` | `100` | Daily budget. One photo uses about 20: 7 for the touch-up, 13 for detection. |

The clean-up needs roughly 350 MB of memory while a photo is being analyzed.

## Testing without keys or cost

```
pip install -r ai_beta/requirements.txt pytest
python -m pytest tests -q          # 14 checks against a test room with known outlines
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
