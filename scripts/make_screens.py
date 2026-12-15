"""Generate synthetic 1512x982 'screens' with labeled buttons at known positions."""

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1512, 982
OUT = Path(__file__).parent / "screens"


def font(size):
    for name in ("Helvetica.ttc", "Arial.ttf", "SFNS.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except Exception:
            continue
    return ImageFont.load_default()


def draw_button(d, rect, label, bg=(235, 235, 238), fg=(20, 20, 20)):
    d.rounded_rectangle(rect, radius=8, fill=bg, outline=(150, 150, 150), width=2)
    f = font(28)
    bbox = d.textbbox((0, 0), label, font=f)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    x = rect[0] + (rect[2] - rect[0] - tw) / 2
    y = rect[1] + (rect[3] - rect[1] - th) / 2 - bbox[1]
    d.text((x, y), label, fill=fg, font=f)


def make_scene(spec, idx):
    img = Image.new("RGB", (W, H), (250, 250, 252))
    d = ImageDraw.Draw(img)
    # window chrome
    d.rectangle((0, 0, W, 60), fill=(225, 228, 232))
    for i, c in enumerate(((255, 95, 86), (255, 189, 46), (39, 201, 63))):
        d.ellipse((30 + i * 35, 22, 48 + i * 35, 40), fill=c)
    d.text((W // 2 - 60, 18), spec.get("title", "My App"), fill=(60, 60, 60), font=font(24))
    truth = {}
    for name, rect in spec["buttons"].items():
        draw_button(d, rect, name)
        truth[name] = [(rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2]
    if "searchbox" in spec:
        r = spec["searchbox"]
        d.rounded_rectangle(r, radius=10, fill=(255, 255, 255), outline=(170, 170, 170), width=2)
        d.text((r[0] + 14, r[1] + (r[3] - r[1]) // 2 - 14), "Search...",
               fill=(150, 150, 150), font=font(24))
        truth["__searchbox"] = [(r[0] + r[2]) / 2, (r[1] + r[3]) / 2]
    path = OUT / f"scene{idx}.png"
    img.save(path)
    return path, truth


def main():
    OUT.mkdir(exist_ok=True)
    scenes = [
        {"title": "Save Dialog", "buttons": {
            "Save": (1180, 860, 1360, 915), "Cancel": (990, 860, 1150, 915),
            "Settings": (60, 860, 260, 915), "Help": (300, 860, 470, 915)},
         "searchbox": (980, 100, 1400, 160)},
        {"title": "Editor", "buttons": {
            "Save": (60, 120, 240, 180), "Cancel": (60, 210, 240, 270),
            "Settings": (60, 300, 240, 360), "Run": (1200, 120, 1400, 180)},
         "searchbox": (500, 700, 1100, 770)},
        {"title": "Mail", "buttons": {
            "Save": (1300, 60, 1470, 120), "Cancel": (1100, 60, 1270, 120),
            "Settings": (660, 470, 860, 540), "Inbox": (60, 60, 300, 120)},
         "searchbox": (60, 400, 460, 460)},
        {"title": "Browser", "buttons": {
            "Save": (700, 830, 880, 890), "Cancel": (910, 830, 1090, 890),
            "Settings": (1180, 830, 1400, 890), "Back": (40, 90, 180, 150)},
         "searchbox": (300, 90, 900, 150)},
        {"title": "Photos", "buttons": {
            "Save": (380, 480, 560, 540), "Cancel": (590, 480, 770, 540),
            "Settings": (800, 480, 1000, 540), "Share": (1030, 480, 1210, 540)},
         "searchbox": (380, 300, 1210, 360)},
    ]
    all_truth = {}
    for i, spec in enumerate(scenes):
        path, truth = make_scene(spec, i)
        all_truth[path.name] = truth
        print(path, truth)
    (OUT / "truth.json").write_text(json.dumps(all_truth, indent=2))


if __name__ == "__main__":
    main()
