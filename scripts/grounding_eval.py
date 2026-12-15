"""Run synthetic screens through the real resize+model+mapping pipeline."""

import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from localdive.model import OllamaBackend
from localdive.screen import image_to_points, load_image_resized, model_image_size

SCREENS = Path(__file__).parent / "screens"
TASKS = {
    "scene0.png": ("click the Settings button", "Settings"),
    "scene1.png": ("click the Run button", "Run"),
    "scene2.png": ("click inside the search box", "__searchbox"),
    "scene3.png": ("click the Save button", "Save"),
    "scene4.png": ("click the Cancel button", "Cancel"),
}


def main():
    truth = json.loads((SCREENS / "truth.json").read_text())
    backend = OllamaBackend()
    screen_w, screen_h = 1512, 982
    max_px = int(os.environ.get("LD_EVAL_PIXELS", "1000000"))
    img_w, img_h = model_image_size(screen_w, screen_h, max_pixels=max_px)
    print(f"model image space: {img_w}x{img_h} (max_pixels={max_px})")

    for fname, (task, key) in TASKS.items():
        png = load_image_resized(str(SCREENS / fname), img_w, img_h)
        t0 = time.time()
        reply = backend.decide(task, [], png, img_w, img_h)
        lat = time.time() - t0
        print(f"\n{fname} task={task!r} latency={lat:.1f}s")
        print(" reply:", json.dumps(reply)[:400])
        acts = reply.get("actions") or []
        click = next((a for a in acts
                      if isinstance(a, dict)
                      and isinstance(a.get("x"), (int, float))
                      and isinstance(a.get("y"), (int, float))), None)
        # tolerate {"x": "123"} style string coords too
        if click is None:
            click = next((a for a in acts
                          if isinstance(a, dict) and "x" in a and "y" in a), None)
        if click and isinstance(click["x"], (int, float)):
            pred_pt = image_to_points(click["x"], click["y"], img_w, img_h,
                                      screen_w, screen_h)
            tx, ty = truth[fname][key]
            err = ((pred_pt[0] - tx) ** 2 + (pred_pt[1] - ty) ** 2) ** 0.5
            print(f" pred(img)=({click['x']},{click['y']}) pred(pt)={pred_pt} "
                  f"true(pt)=({tx:.0f},{ty:.0f}) err={err:.0f}pt")
        elif click and isinstance(click["x"], str):
            try:
                pred_pt = image_to_points(float(click["x"]), float(click["y"]),
                                          img_w, img_h, screen_w, screen_h)
                tx, ty = truth[fname][key]
                err = ((pred_pt[0] - tx) ** 2 + (pred_pt[1] - ty) ** 2) ** 0.5
                print(f" pred(img)=({click['x']},{click['y']}) pred(pt)={pred_pt} "
                      f"true(pt)=({tx:.0f},{ty:.0f}) err={err:.0f}pt [str coords]")
            except Exception as e:
                print(f" malformed coords: {e}")
        else:
            print(" no usable coordinate action in reply")


if __name__ == "__main__":
    main()
