"""Run the whole app on this machine with stand-in AI providers (no keys, no cost).

    python tests/run_local.py            then open http://localhost:8765
    access code: local-test-access-code-000000

The stand-ins only know the built-in test room (tests/room.jpg is written on start).
"""
import os, sys
here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here)); sys.path.insert(0, here)
os.environ.setdefault("BETA_ACCESS_TOKEN", "local-test-access-code-000000")
os.environ.setdefault("FAL_KEY", "stand-in"); os.environ.setdefault("OPENAI_API_KEY", "stand-in")
os.environ.setdefault("BETA_DAILY_CALLS", "500")   # local stand-ins cost nothing
from PIL import Image
import fake_providers as F, room_scene as scene
from ai_beta import app as A

img, truth, prot = scene.build()
Image.fromarray(img).save(os.path.join(here, "room.jpg"), quality=92)
p = scene.detector(truth, prot, miss_baseboard=True, leak_small=True, amp=8.0)
A.requests.post = F.make({"wall": p["wall"], "ceiling": p["ceiling"], "baseboard": p["trim"][:-1], "door frame": p["trim"][-1:], "door": p["door"], "window": p["window"], "furniture": p["furniture"], "light fixture": p["fixtures"]})
if __name__ == "__main__":
    A.app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "8765")), threaded=True)
