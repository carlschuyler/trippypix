#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pillow>=10.1", "pillow-heif", "numpy", "reverse_geocoder", "pycountry", "piexif"]
# ///
"""Diamond photo collage helper.

  prep    extract HEICs (zips + loose) and level photos (not-diag/: HEIC/JPG/PNG) into photos/, make web/img/*.jpg
          (and their small copies, web/img/sm/), update manifest.json, write contact-sheet.jpg (diagonal photos) and
          contact-upright.jpg (upright photos, with their diamond window)

  --set NAME  work on another photo set instead: inputs in sets/NAME/src/ (zips and loose
          HEIC/JPG/PNG, videos ignored), originals in sets/NAME/photos/, sets/NAME/manifest.json,
          JPEGs in web/img-NAME/. Photos in a named set are upright, unless the manifest
          already gives them a diagonal rotation (diamond photos from `crop`).
  smalls  make the small copies (web/img/sm/, 512px) the grid and collages load; prep does this too
  build   manifest.json -> web/photos.js (--img-base: load JPEGs from elsewhere, e.g. S3)
  serve   serve web/ on http://localhost:PORT (canvas export needs http, not file://),
          plus /api/favorites (kept in memory) and the crop editor (edit.html: drag the diamond
          over each level photo, saved to the manifest's focus and size)
  render  draw a layout JSON exported by the web page from the full-res originals
  crop DIR  the crop editor on any directory of photos (HEIC/JPG/PNG): place each one's diamond,
          and get diamond photos in DIR/diamonds/ (square JPEGs, the scene turned 45 degrees, as
          the diagonal photos are; manifest.json there gives their rotation)
"""

import argparse
import functools
import http.server
import json
import math
import shutil
import sys
import threading
import urllib.parse
import zipfile
from pathlib import Path
from typing import ClassVar

import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFilter, ImageFont, ImageOps
from pillow_heif import register_heif_opener

register_heif_opener()

ROOT = Path(__file__).resolve().parent
PHOTOS = ROOT / "photos"
WEB = ROOT / "web"
IMG = WEB / "img"
MANIFEST = ROOT / "manifest.json"
ALBUMS = ROOT / "albums.json"     # optional: {key: {"title": ..., "photos": [names]}}
EXCLUDE = ROOT / "exclude.txt"   # photos removed from the set: one name per line, prep never adds them
SHEETS = ROOT                    # where contact sheets go
UPRIGHT_SRC = ROOT / "not-diag"  # photos taken level (not tilted 45 degrees)
SET: str | None = None           # named photo set (--set), or None for the main one
STILLS = (".heic", ".jpg", ".jpeg", ".png")
SMALL = 512                      # longest side of the small copies (IMG/sm/) the grid and collages load
OWNER = "Carlton Schuyler"   # photographer and copyright holder of every photo


def use_set(name: str) -> None:
    """Point every path at photo set `name` (see --set)."""
    global SET, PHOTOS, IMG, MANIFEST, SHEETS, ALBUMS, EXCLUDE
    if not name.replace("-", "").isalnum() or name != name.lower():
        sys.exit(f"set name must be lowercase letters, digits and dashes: {name!r}")
    SET, SHEETS = name, ROOT / "sets" / name
    PHOTOS, MANIFEST, IMG = SHEETS / "photos", SHEETS / "manifest.json", WEB / f"img-{name}"
    ALBUMS = SHEETS / "albums.json"
    EXCLUDE = SHEETS / "exclude.txt"


def original(stem: str) -> Path:
    """A photo's original file, whatever its extension."""
    for p in PHOTOS.glob(f"{stem}.*"):
        if p.suffix.lower() in STILLS:
            return p
    raise FileNotFoundError(f"no original for {stem} in {PHOTOS}")
ANGLES = (45, -45, 135, -135)  # manifest values for diagonal photos: degrees clockwise
# Upright photos have manifest value {"rot": 0, "focus": [fx, fy], "size": s}: they show through a
# diamond window, cut from a square crop centered (as far as it fits) on focus (0..1 fractions) whose
# side is s (0..1, default 1) times the photo's shorter side.


def load(path: Path, size: int | None = None) -> Image.Image:
    im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    if size:
        im = im.resize((size, size), Image.LANCZOS)
    return im


def is_upright(v) -> bool:
    return isinstance(v, dict) and v.get("rot") == 0


def crop_box(w: int, h: int, focus, size: float = 1.0) -> tuple[int, int, int, int]:
    """Square of side size * min(w, h) inside w x h, centered on focus as far as it fits. Matches the page."""
    side = max(1, round(min(w, h) * size))
    x0 = min(max(round(focus[0] * w - side / 2), 0), w - side)
    y0 = min(max(round(focus[1] * h - side / 2), 0), h - side)
    return x0, y0, x0 + side, y0 + side


def saliency_focus(path: Path) -> list[float]:
    """Where the interesting part of a photo is: centroid of a spectral-residual saliency map
    (Hou & Zhang 2007), with a mild center bias. Returns [fx, fy] as fractions."""
    im = Image.open(path).convert("L")
    w, h = im.size
    g = np.asarray(im.resize((128, 128), Image.BILINEAR), np.float32)
    f = np.fft.fft2(g)
    logamp, phase = np.log(np.abs(f) + 1e-6), np.angle(f)
    k = np.ones((3, 3), np.float32) / 9
    smooth = sum(np.roll(np.roll(logamp, dy, 0), dx, 1) * k[dy + 1, dx + 1] for dy in (-1, 0, 1) for dx in (-1, 0, 1))
    sal = np.abs(np.fft.ifft2(np.exp(logamp - smooth + 1j * phase))) ** 2
    sal = np.asarray(Image.fromarray(sal.astype(np.float32), "F").resize((128, 128)), np.float32)
    sal = np.asarray(Image.fromarray((sal / sal.max() * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(6)), np.float32)
    ys, xs = np.mgrid[0:128, 0:128] / 127.0
    sal *= np.exp(-(((xs - 0.5) ** 2) + ((ys - 0.5) ** 2)) / 0.18)   # center bias
    sal = np.where(sal >= np.quantile(sal, 0.9), sal, 0)               # strongest 10%
    total = sal.sum() or 1
    fx, fy = float((sal * xs).sum() / total), float((sal * ys).sum() / total)
    del w, h
    return [round(fx, 3), round(fy, 3)]


def taken_year(path: Path) -> str | None:
    """Year the photo was taken, from its EXIF, if known."""
    taken = Image.open(path).getexif().get_ifd(0x8769).get(0x9003)
    return taken[:4] if taken and taken[:4].isdigit() else None


def stamp(jpg: Path, year: str | None) -> None:
    """Write the copyright notice into the JPEG's EXIF (Artist and Copyright), losslessly: the
    image data isn't re-encoded. The web JPEGs carry no other metadata (no GPS)."""
    import piexif
    notice = f"Copyright {year + ' ' if year else ''}{OWNER}. All rights reserved."
    try:                                         # already stamped: leave the file (and its date) alone,
        zeroth = piexif.load(str(jpg))["0th"]    # so uploads see only the JPEGs that really changed
        if zeroth.get(piexif.ImageIFD.Artist) == OWNER.encode() and zeroth.get(piexif.ImageIFD.Copyright) == notice.encode():
            return
    except (ValueError, KeyError, OSError):
        pass
    piexif.insert(piexif.dump({"0th": {piexif.ImageIFD.Artist: OWNER.encode(),
                                       piexif.ImageIFD.Copyright: notice.encode()}}), str(jpg))


def make_smalls(stems: set[str]) -> None:
    """Small copies of the set's JPEGs in IMG/sm/: made when missing or older than the JPEG (prep
    stamps JPEGs after converting them); copies of photos no longer in the set are removed."""
    out = IMG / "sm"
    out.mkdir(parents=True, exist_ok=True)
    for p in out.glob("*.jpg"):
        if p.stem not in stems:
            p.unlink()
    for i, stem in enumerate(sorted(stems), 1):
        jpg, sm = IMG / f"{stem}.jpg", out / f"{stem}.jpg"
        if jpg.exists() and (not sm.exists() or sm.stat().st_mtime < jpg.stat().st_mtime):
            im = Image.open(jpg)
            exif = im.info.get("exif", b"")              # keep the copyright stamp
            im.thumbnail((SMALL, SMALL), Image.LANCZOS)
            im.save(sm, quality=82, exif=exif)
        print(f"\r{i}/{len(stems)} small copies", end="", file=sys.stderr)
    print(file=sys.stderr)


def smalls(_args) -> None:
    make_smalls({p.stem for p in IMG.glob("*.jpg")})


def stamp_all(srcs: list[Path]) -> None:
    for i, f in enumerate(srcs, 1):
        stamp(IMG / f"{f.stem}.jpg", taken_year(f))
        print(f"\r{i}/{len(srcs)} copyright", end="", file=sys.stderr)
    print(file=sys.stderr)


def read_exclude() -> set[str]:
    return {ln.strip() for ln in EXCLUDE.read_text().splitlines() if ln.strip() and not ln.startswith("#")} \
        if EXCLUDE.exists() else set()


def remove_photo(name: str) -> bool:
    """Take a photo out of the set: onto the exclude list (prep won't add it back), out of the
    manifest and albums, its web JPEG deleted. The original stays where it is."""
    m = read_manifest()
    if name not in m:
        return False
    if name not in read_exclude():
        text = EXCLUDE.read_text() if EXCLUDE.exists() else "# Photos removed from this set (prep never adds them back).\n"
        EXCLUDE.write_text(text + ("" if text.endswith("\n") else "\n") + name + "\n")
    del m[name]
    MANIFEST.write_text(json.dumps(m, indent=2) + "\n")
    if ALBUMS.exists():
        albums = json.loads(ALBUMS.read_text())
        for a in albums.values():
            a["photos"] = [n for n in a["photos"] if n != name]
        ALBUMS.write_text(json.dumps(albums, indent=2) + "\n")
    (IMG / f"{name}.jpg").unlink(missing_ok=True)
    (IMG / "sm" / f"{name}.jpg").unlink(missing_ok=True)
    return True


def read_manifest() -> dict:
    return json.loads(MANIFEST.read_text()) if MANIFEST.exists() else {}


def diamond(im: Image.Image, rot: int) -> Image.Image:
    # PIL rotates counter-clockwise
    return im.convert("RGBA").rotate(-rot, resample=Image.BICUBIC, expand=True)


def prep_set() -> None:
    """Named set: stills from sets/NAME/src/ (zips and loose files), upright unless the manifest
    already gives a diagonal rotation (e.g. diamond photos from `crop`). Photos named in
    sets/NAME/exclude.txt (one name per line, without extension) are never taken, and are removed
    from the set if already there."""
    src = SHEETS / "src"
    PHOTOS.mkdir(parents=True, exist_ok=True)
    IMG.mkdir(parents=True, exist_ok=True)
    exclude = read_exclude()
    removed = 0
    for p in list(PHOTOS.iterdir()):                  # drop excluded photos already in the set
        if p.stem in exclude:
            p.unlink()
            (IMG / f"{p.stem}.jpg").unlink(missing_ok=True)
            (IMG / "sm" / f"{p.stem}.jpg").unlink(missing_ok=True)
            removed += 1
    if removed:
        print(f"removed {removed} excluded photo(s)", file=sys.stderr)
    have = {p.stem for p in PHOTOS.iterdir()}
    seen, dups = set(), []

    def take(name: str, open_src) -> None:
        p = Path(name)
        if p.suffix.lower() not in STILLS or p.name.startswith(".") or p.stem in exclude:
            return                                    # videos, folders, dotfiles, excluded
        if p.stem in seen:
            dups.append(p.name)                       # same name from another source: keep the first
            return
        seen.add(p.stem)
        if p.stem not in have:
            with open_src() as f, open(PHOTOS / p.name, "wb") as out:
                shutil.copyfileobj(f, out)

    for z in sorted(src.glob("*.zip")):
        with zipfile.ZipFile(z) as zf:
            for n in zf.namelist():
                take(Path(n).name, lambda n=n: zf.open(n))
    for f in sorted(src.iterdir()):
        if f.suffix.lower() != ".zip":
            take(f.name, functools.partial(f.open, "rb"))   # opened in take(), in a with block
    if dups:
        print(f"skipped {len(dups)} duplicate name(s): {', '.join(sorted(dups))}", file=sys.stderr)

    srcs = sorted(p for p in PHOTOS.iterdir() if p.suffix.lower() in STILLS)
    for i, f in enumerate(srcs, 1):
        jpg = IMG / f"{f.stem}.jpg"
        if not jpg.exists():
            im = load(f)
            im.thumbnail((1600, 1600), Image.LANCZOS)
            im.save(jpg, quality=88)
        print(f"\r{i}/{len(srcs)} converted", end="", file=sys.stderr)
    print(file=sys.stderr)

    stamp_all(srcs)
    make_smalls({f.stem for f in srcs})
    manifest = {k: v for k, v in read_manifest().items() if k not in exclude}
    for f in srcs:
        v = manifest.get(f.stem)
        if not is_upright(v) and v not in ANGLES:
            manifest[f.stem] = {"rot": 0, "focus": saliency_focus(IMG / f"{f.stem}.jpg")}
    MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n")
    contact_upright([f for f in srcs if is_upright(manifest[f.stem])], manifest)
    print(f"{len(srcs)} photos in set {SET}; check {(SHEETS / 'contact-upright.jpg').relative_to(ROOT)} and adjust a"
          f" photo's focus in {MANIFEST.relative_to(ROOT)} if its diamond misses")


def prep(_args) -> None:
    if SET:
        return prep_set()
    PHOTOS.mkdir(exist_ok=True)
    IMG.mkdir(parents=True, exist_ok=True)
    exclude = read_exclude()                         # removed from the set: never taken again
    for z in sorted(ROOT.glob("*.zip")):
        with zipfile.ZipFile(z) as zf:
            for n in zf.namelist():
                dest = PHOTOS / Path(n).name
                if n.upper().endswith(".HEIC") and not dest.exists() and dest.stem not in exclude:
                    with zf.open(n) as src, open(dest, "wb") as out:
                        shutil.copyfileobj(src, out)
    level = [f for f in UPRIGHT_SRC.glob("*") if f.suffix.lower() in STILLS] if UPRIGHT_SRC.exists() else []
    for f in [*ROOT.glob("*.HEIC"), *level]:
        if not (PHOTOS / f.name).exists() and f.stem not in exclude:
            shutil.copy2(f, PHOTOS / f.name)
    upright = {f.stem for f in level}

    srcs = sorted(f for f in PHOTOS.iterdir() if f.suffix.lower() in STILLS and f.stem not in exclude)
    for i, f in enumerate(srcs, 1):
        jpg = IMG / f"{f.stem}.jpg"
        if not jpg.exists():
            im = load(f)
            im.thumbnail((1600, 1600), Image.LANCZOS)   # keeps aspect; diagonal photos are square
            im.save(jpg, quality=88)
        print(f"\r{i}/{len(srcs)} converted", end="", file=sys.stderr)
    print(file=sys.stderr)

    stamp_all(srcs)
    make_smalls({f.stem for f in srcs})
    manifest = {k: v for k, v in read_manifest().items() if k not in exclude}
    for f in srcs:
        if f.stem in upright and not is_upright(manifest.get(f.stem)):
            manifest[f.stem] = {"rot": 0, "focus": saliency_focus(IMG / f"{f.stem}.jpg")}
        manifest.setdefault(f.stem, None)
    MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n")

    diag = [f for f in srcs if not is_upright(manifest[f.stem])]
    contact_sheet(diag, manifest)
    contact_upright([f for f in srcs if is_upright(manifest[f.stem])], manifest)
    print(f"{len(srcs)} photos; set rotations ({ANGLES}) for diagonal ones in {MANIFEST.name} using contact-sheet.jpg;")
    print("upright ones: check contact-upright.jpg, adjust a photo's focus in the manifest if its diamond misses")


def contact_sheet(srcs: list[Path], manifest: dict) -> None:
    t = 240  # square thumb side; rotated it spans t*sqrt2
    cell = int(t * math.sqrt(2)) + 10
    label_h = 28
    cols = 2  # photos per row, each shown at every angle
    rows = math.ceil(len(srcs) / cols)
    sheet = Image.new("RGB", (cols * len(ANGLES) * cell, rows * (cell + label_h)), "#222")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=18)
    for k, f in enumerate(srcs):
        thumb = Image.open(IMG / f"{f.stem}.jpg").resize((t, t), Image.LANCZOS)
        x0, y0 = (k % cols) * len(ANGLES) * cell, (k // cols) * (cell + label_h)
        for j, rot in enumerate(ANGLES):
            d = diamond(thumb, rot)
            sheet.paste(d, (x0 + j * cell + (cell - d.width) // 2, y0 + (cell - d.height) // 2), d)
            mark = " *" if manifest.get(f.stem) == rot else ""
            draw.text((x0 + j * cell + 8, y0 + cell), f"{f.stem} {rot}{mark}", fill="#eee", font=font)
    sheet.save(SHEETS / "contact-sheet.jpg", quality=85)


def contact_upright(srcs: list[Path], manifest: dict) -> None:
    """Each upright photo with its diamond window outlined (red) and focus point marked."""
    t, label_h, cols = 300, 28, 5
    rows = math.ceil(len(srcs) / cols)
    sheet = Image.new("RGB", (cols * (t + 10), rows * (t + label_h + 10)), "#222")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=18)
    for k, f in enumerate(srcs):
        im = Image.open(IMG / f"{f.stem}.jpg").convert("RGB")
        im.thumbnail((t, t), Image.LANCZOS)
        x0, y0 = (k % cols) * (t + 10) + (t - im.width) // 2, (k // cols) * (t + label_h + 10) + (t - im.height) // 2
        sheet.paste(im, (x0, y0))
        fx, fy = manifest[f.stem]["focus"]
        a, b, c, _ = crop_box(im.width, im.height, (fx, fy), manifest[f.stem].get("size", 1))
        r = (c - a) / 2
        cx, cy = x0 + a + r, y0 + b + r
        draw.polygon([(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)], outline="#ff3030", width=3)
        draw.ellipse([x0 + fx * im.width - 5, y0 + fy * im.height - 5, x0 + fx * im.width + 5, y0 + fy * im.height + 5], fill="#ffd000")
        draw.text(((k % cols) * (t + 10) + 6, (k // cols) * (t + label_h + 10) + t + 4), f.stem, fill="#eee", font=font)
    sheet.save(SHEETS / "contact-upright.jpg", quality=85)


def photo_meta(path: Path) -> dict:
    """What the page shows about a photo, from its EXIF. Missing fields are left out."""
    ex = Image.open(path).getexif()
    exif, gps = ex.get_ifd(0x8769), ex.get_ifd(0x8825)
    m: dict = {}
    if taken := exif.get(0x9003):  # DateTimeOriginal "YYYY:MM:DD HH:MM:SS"
        d, t = taken.split(" ")
        m["taken"] = d.replace(":", "-") + " " + t + (" " + exif[0x9011] if 0x9011 in exif else "")
    if 2 in gps and 4 in gps:
        def deg(v, ref: str) -> float:
            x = float(v[0]) + float(v[1]) / 60 + float(v[2]) / 3600
            return round(-x if ref in ("S", "W") else x, 6)
        m["lat"], m["lon"] = deg(gps[2], gps.get(1, "N")), deg(gps[4], gps.get(3, "E"))
        if 6 in gps:
            m["altitude"] = round(float(gps[6]) * (-1 if gps.get(5) == 1 else 1))
        if 31 in gps:
            m["accuracy"] = round(float(gps[31]))
        if 17 in gps:
            m["bearing"] = round(float(gps[17]))
    camera = " ".join(x for x in (ex.get(0x010F), ex.get(0x0110)) if x)
    if camera:
        m["camera"] = camera
    for key, tag in (("lens", 0xA434), ("focal35", 0xA405), ("iso", 0x8827)):
        if tag in exif:
            m[key] = exif[tag]
    if 0x829D in exif:
        m["aperture"] = f"f/{float(exif[0x829D]):g}"
    if 0x829A in exif:
        e = float(exif[0x829A])
        m["exposure"] = f"1/{round(1 / e)} s" if 0 < e < 1 else f"{e:g} s"
    return m


def add_places(photos: list[dict]) -> None:
    """Name the place each photo was taken (nearest town, region, country) from its GPS position.
    Offline: reverse_geocoder ships GeoNames' towns of 1,000+ people, so no position leaves this
    machine."""
    located = [p for p in photos if "lat" in p["meta"]]
    if not located:
        return
    import pycountry
    import reverse_geocoder
    hits = reverse_geocoder.search([(p["meta"]["lat"], p["meta"]["lon"]) for p in located], mode=1, verbose=False)
    for p, h in zip(located, hits, strict=True):
        country = pycountry.countries.get(alpha_2=h["cc"])
        parts = [h["name"], h["admin1"], getattr(country, "common_name", None) or getattr(country, "name", h["cc"])]
        place = []
        for part in parts:                            # drop empty and repeated parts ("Ghent, Ghent")
            if part and part not in place:
                place.append(part)
        p["meta"]["place"] = ", ".join(place)


def build(args) -> None:
    manifest = read_manifest()
    def ok(v) -> bool:
        return v in ANGLES or (is_upright(v) and len(v.get("focus", ())) == 2)

    bad = [k for k, v in manifest.items() if not ok(v)]
    if bad:
        print(f"skipping (set one of {ANGLES} in {MANIFEST.name}): {', '.join(bad)}", file=sys.stderr)
    photos = []
    for k, v in manifest.items():
        if not ok(v):
            continue
        entry = {"name": k, "rot": v} if not is_upright(v) else \
            {"name": k, "rot": 0, "focus": v["focus"], **({"size": v["size"]} if v.get("size", 1) != 1 else {})}
        photos.append({**entry, "meta": photo_meta(original(k))})
    add_places(photos)
    out = Path(args.out) if args.out else WEB / "photos.js"
    img_base = args.img_base or (f"{IMG.name}/" if SET else None)   # a named set's JPEGs: web/img-NAME/
    base = f"window.IMG_BASE = {json.dumps(img_base)};\n" if img_base else ""
    albums = read_albums({p["name"] for p in photos})
    js = f"window.ALBUMS = {json.dumps(albums, indent=1)};\n" if albums else ""
    out.write_text(base + js + "window.PHOTOS = " + json.dumps(photos, indent=1) + ";\n")
    print(f"wrote {out} ({len(photos)} photos, {len(albums)} albums)")


def read_albums(names: set[str]) -> dict:
    """The set's albums (ALBUMS file, if any), each keeping only photos in this build."""
    if not ALBUMS.exists():
        return {}
    albums = {}
    for key, a in json.loads(ALBUMS.read_text()).items():
        missing = [n for n in a["photos"] if n not in names]
        if missing:
            print(f"album {key}: not in this build, left out: {', '.join(missing)}", file=sys.stderr)
        albums[key] = {"title": a.get("title", key), "photos": [n for n in a["photos"] if n in names]}
    return albums


def valid_crop(body) -> tuple[str, list[float], float]:
    """(name, focus, size) from a crop editor request, or ValueError."""
    name, focus, size = body["name"], body["focus"], float(body["size"])
    if not isinstance(name, str) or not isinstance(focus, list) or len(focus) != 2:
        raise ValueError("expected {name, focus: [fx, fy], size}")
    fx, fy = (float(v) for v in focus)
    if not (0 <= fx <= 1 and 0 <= fy <= 1 and 0.1 <= size <= 1):
        raise ValueError("focus must be 0..1, size 0.1..1")
    return name, [round(fx, 4), round(fy, 4)], round(size, 4)


class Handler(http.server.SimpleHTTPRequestHandler):
    """Static files from web/, plus GET/POST /api/favorites (in memory: lost when serve stops) and,
    for the crop editor, GET /api/crops and POST /api/crop (written to the manifest)."""

    lock = threading.Lock()
    favorites: ClassVar[set[str]] = set()   # shared by all requests

    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(WEB), **kw)

    def end_headers(self) -> None:
        # dev server: always revalidate, so rebuilt photos.js / edited page show on a plain reload
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def send_json(self, data) -> None:
        body = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/favorites":
            with self.lock:
                return self.send_json(sorted(self.favorites))
        if self.path == "/api/crops":
            with self.lock:
                return self.send_json(self.crops_list())
        return super().do_GET()

    # crop editor: the set's photos, in manifest order (level ones croppable, diagonal ones shown as
    # they are); crops saved to the manifest; Delete takes a photo out of the set
    def crops_list(self) -> dict:
        m = read_manifest()
        return {"note": "Changes go into the manifest. Rebuild (restart ./run-dev) to see them in the collage"
                        " views, and deploy to publish them.", "canDelete": True,
                "photos": [{"name": k, "url": f"{IMG.name}/{k}.jpg", "focus": v["focus"], "size": v.get("size", 1)}
                           if is_upright(v) else {"name": k, "url": f"{IMG.name}/{k}.jpg", "rot": v}
                           for k, v in m.items() if is_upright(v) or v in ANGLES]}

    def photo_delete(self, name: str) -> bool:
        return remove_photo(name)

    def crop_save(self, name: str, focus: list[float], size: float) -> bool:
        m = read_manifest()
        if not is_upright(m.get(name)):
            return False
        m[name] = {**m[name], "focus": focus, "size": size}
        if size == 1:
            del m[name]["size"]
        MANIFEST.write_text(json.dumps(m, indent=2) + "\n")
        return True

    def read_body(self):
        return json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")

    def do_POST(self):
        if self.path == "/api/delete":
            try:
                name = self.read_body()["name"]
            except (ValueError, KeyError, TypeError):
                return self.send_error(400, "expected {name}")
            with self.lock:
                if not isinstance(name, str) or not self.photo_delete(name):
                    return self.send_error(400, "not a photo here")
            return self.send_json({"deleted": name})
        if self.path == "/api/crop":
            try:
                name, focus, size = valid_crop(self.read_body())
            except (ValueError, KeyError, TypeError) as e:
                return self.send_error(400, str(e))
            with self.lock:
                if not self.crop_save(name, focus, size):
                    return self.send_error(400, "not a photo here")
            return self.send_json({"name": name, "focus": focus, "size": size})
        if self.path != "/api/favorites":
            return self.send_error(404)
        try:
            body = self.read_body()
            name, fav = body["name"], bool(body["favorite"])
        except (ValueError, KeyError, TypeError):
            return self.send_error(400, "expected {name, favorite}")
        if name not in read_manifest():
            return self.send_error(400, "unknown photo")
        with self.lock:
            (self.favorites.add if fav else self.favorites.discard)(name)
            favs = sorted(self.favorites)
        return self.send_json(favs)


def serve(args) -> None:
    with http.server.ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as httpd:
        print(f"http://localhost:{args.port}/")
        httpd.serve_forever()


def diamond_file(src: Path, focus, size: float) -> Image.Image:
    """A level photo as a diamond photo, stored the way the diagonal ones are: the square crop's
    diamond, turned 45 degrees counterclockwise so it fills a square. Turned back 45 degrees
    clockwise (rotation 45 in a manifest) it is level again."""
    im = load(src)
    sq = im.crop(crop_box(im.width, im.height, focus, size))
    n = sq.width
    side = max(1, round(n / math.sqrt(2)))
    turned = sq.rotate(45, resample=Image.BICUBIC)           # PIL: counterclockwise
    a = (n - side) // 2
    return turned.crop((a, a, a + side, a + side))


class CropDir:
    """A directory of photos for the crop editor; its output in DIR/diamonds/."""

    def __init__(self, root: Path):
        self.root, self.out = root, root / "diamonds"
        self.preview, self.crops_file, self.manifest = self.out / ".preview", self.out / "crops.json", self.out / "manifest.json"
        self.srcs = {p.stem: p for p in sorted(root.iterdir()) if p.suffix.lower() in STILLS and not p.name.startswith(".")}
        if not self.srcs:
            sys.exit(f"no photos (HEIC/JPG/PNG) in {root}")
        self.preview.mkdir(parents=True, exist_ok=True)
        crops = self.read(self.crops_file)
        for i, (stem, src) in enumerate(self.srcs.items(), 1):   # browser-viewable previews, default crops
            pv = self.preview / f"{stem}.jpg"
            if not pv.exists():
                im = load(src)
                im.thumbnail((1600, 1600), Image.LANCZOS)
                im.save(pv, quality=88)
            if stem not in crops:
                crops[stem] = {"focus": saliency_focus(pv), "size": 1}
            print(f"\r{i}/{len(self.srcs)} previews", end="", file=sys.stderr)
        print(file=sys.stderr)
        self.crops_file.write_text(json.dumps(crops, indent=2) + "\n")
        for i, stem in enumerate(self.srcs, 1):                   # every photo gets a diamond file
            if not (self.out / f"{stem}.jpg").exists():
                self.write(stem, crops[stem])
            print(f"\r{i}/{len(self.srcs)} diamond photos", end="", file=sys.stderr)
        print(file=sys.stderr)

    @staticmethod
    def read(path: Path) -> dict:
        return json.loads(path.read_text()) if path.exists() else {}

    def write(self, stem: str, crop: dict) -> None:
        # keep the original's metadata (date taken, place, camera); the pixels are already upright
        exif = Image.open(self.srcs[stem]).getexif()
        exif[0x0112] = 1                                             # Orientation: as stored
        diamond_file(self.srcs[stem], crop["focus"], crop.get("size", 1)).save(
            self.out / f"{stem}.jpg", quality=92, exif=exif.tobytes())
        m = self.read(self.manifest)
        m[stem] = 45
        self.manifest.write_text(json.dumps(dict(sorted(m.items())), indent=2) + "\n")


class CropDirHandler(Handler):
    """The crop editor for a CropDir: previews at /crop-previews/, crops saved in the directory."""

    cdir: ClassVar[CropDir]

    def do_GET(self):
        if self.path.startswith("/crop-previews/"):
            stem = urllib.parse.unquote(self.path.split("/", 2)[2].split("?")[0]).removesuffix(".jpg")
            pv = self.cdir.preview / f"{stem}.jpg"
            if stem not in self.cdir.srcs or not pv.exists():
                return self.send_error(404)
            body = pv.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return None
        return super().do_GET()

    def crops_list(self) -> dict:
        crops = self.cdir.read(self.cdir.crops_file)
        return {"note": f"Each change rewrites that photo's diamond photo in {self.cdir.out}"
                        " (rotation 45 in its manifest.json).",
                "photos": [{"name": k, "url": "crop-previews/" + urllib.parse.quote(k) + ".jpg",
                            "focus": crops[k]["focus"], "size": crops[k].get("size", 1)} for k in self.cdir.srcs]}

    def photo_delete(self, name: str) -> bool:
        return False                             # a plain directory: nothing to take photos out of

    def crop_save(self, name: str, focus: list[float], size: float) -> bool:
        if name not in self.cdir.srcs:
            return False
        crops = self.cdir.read(self.cdir.crops_file)
        crops[name] = {"focus": focus, "size": size}
        self.cdir.crops_file.write_text(json.dumps(crops, indent=2) + "\n")
        self.cdir.write(name, crops[name])
        return True


def crop(args) -> None:
    root = Path(args.dir).expanduser().resolve()
    if not root.is_dir():
        sys.exit(f"not a directory: {root}")
    CropDirHandler.cdir = CropDir(root)
    with http.server.ThreadingHTTPServer(("127.0.0.1", args.port), CropDirHandler) as httpd:
        print(f"http://localhost:{args.port}/edit.html  (writing to {CropDirHandler.cdir.out})")
        httpd.serve_forever()


def curve(t: np.ndarray, sharp: float) -> np.ndarray:
    """Seam weight; f(t) + f(1-t) = 1 so neighbors sum to 1. Matches the page."""
    a, b = t**sharp, (1 - t) ** sharp
    return a / (a + b)


def composite(tiles: list, width: int, height: int, k: float, bg: str, blend: float, sharp: float) -> Image.Image:
    """Same compositing as the page: feathered tiles summed by weight, normalized, bg where weights < 1."""
    H, W = round(height * k), round(width * k)
    blend *= k
    acc = np.zeros((H, W, 3), np.float32)
    wsum = np.zeros((H, W), np.float32)
    for tl in tiles:
        side = tl["d"] * k / math.sqrt(2) + 2 * blend   # footprint square incl. feather
        if "focus" in tl:                                # upright photo: level image, diamond window
            n = max(1, round(side * math.sqrt(2)))
            full = load(original(tl["name"]))
            img = full.crop(crop_box(*full.size, tl["focus"], tl.get("size", 1))).resize((n, n), Image.LANCZOS)
            c = np.arange(n) + 0.5 - n / 2
            xx, yy = np.meshgrid(c, c)
            u, v = (xx + yy) / math.sqrt(2), (xx - yy) / math.sqrt(2)   # footprint axes (45 degrees)
            eu, ev = side / 2 - np.abs(u), side / 2 - np.abs(v)
            if blend > 0:
                mask_a = curve(np.clip(eu / (2 * blend), 0, 1), sharp) * curve(np.clip(ev / (2 * blend), 0, 1), sharp)
            else:
                mask_a = ((eu >= 0) & (ev >= 0)).astype(np.float32)
            mask = Image.fromarray(mask_a.astype(np.float32), "F")
        else:
            n = max(1, round(side))
            img = load(original(tl["name"]), n)
            x = np.arange(n) + 0.5
            ramp = curve(np.clip(np.minimum(x, n - x) / (2 * blend), 0, 1), sharp) if blend > 0 else np.ones(n)
            mask = Image.fromarray(np.outer(ramp, ramp).astype(np.float32), "F")
        rgb = np.asarray(img.rotate(-tl["rot"], resample=Image.BICUBIC, expand=True), np.float32)
        w = np.asarray(mask.rotate(-tl["rot"], resample=Image.BILINEAR, expand=True), np.float32)
        h, wd = w.shape
        x0, y0 = round(tl["cx"] * k - wd / 2), round(tl["cy"] * k - h / 2)
        ys, xs = slice(max(y0, 0), min(y0 + h, H)), slice(max(x0, 0), min(x0 + wd, W))
        ty, tx = slice(ys.start - y0, ys.stop - y0), slice(xs.start - x0, xs.stop - x0)
        if ys.start < ys.stop and xs.start < xs.stop:
            acc[ys, xs] += rgb[ty, tx] * w[ty, tx, None]
            wsum[ys, xs] += w[ty, tx]
    color = acc / np.maximum(wsum, 1e-6)[..., None]
    alpha = np.minimum(wsum, 1)[..., None]
    bgc = np.array(ImageColor.getrgb(bg), np.float32)
    return Image.fromarray(np.clip(color * alpha + bgc * (1 - alpha) + 0.5, 0, 255).astype(np.uint8))


def render(args) -> None:
    """Flat layout -> one image. Sphere (cube) layout -> its six faces as a 3x2 sheet, --width per face."""
    layout = json.loads(Path(args.layout).read_text())
    if layout.get("border") == "glass":
        sys.exit("stained-glass borders are drawn by the page only: use its Download PNG")
    opts = {"bg": layout["bg"], "blend": layout.get("blend", 0), "sharp": layout.get("sharp", 1)}
    k = args.width / layout["width"]
    if "faces" in layout:
        faces = []
        for i, tiles in enumerate(layout["faces"], 1):
            faces.append(composite(tiles, layout["width"], layout["height"], k, **opts))
            print(f"\r{i}/6 faces", end="", file=sys.stderr)
        f = faces[0].width
        out = Image.new("RGB", (3 * f, 2 * f))
        for i, im in enumerate(faces):
            out.paste(im, ((i % 3) * f, (i // 3) * f))
    else:
        out = composite(layout["tiles"], layout["width"], layout["height"], k, **opts)
        print("\r1/1", end="", file=sys.stderr)
    print(file=sys.stderr)
    out.save(args.output, quality=92)
    print(f"wrote {args.output} ({out.width}x{out.height})")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--set", help="photo set to work on (default: the main one)")
    sub = p.add_subparsers(required=True)
    sub.add_parser("prep").set_defaults(fn=prep)
    sub.add_parser("smalls").set_defaults(fn=smalls)
    b = sub.add_parser("build")
    b.add_argument("--img-base", help="URL prefix the page loads photo JPEGs from (default: img/ beside the page,"
                   " or img-NAME/ for --set NAME)")
    b.add_argument("--out", help="where to write photos.js (default: web/photos.js)")
    b.set_defaults(fn=build)
    s = sub.add_parser("serve")
    s.add_argument("--port", type=int, default=8000)
    s.set_defaults(fn=serve)
    r = sub.add_parser("render")
    r.add_argument("layout")
    r.add_argument("-o", "--output", default="collage.jpg")
    r.add_argument("--width", type=int, default=4000, help="output width (per face for sphere layouts)")
    r.set_defaults(fn=render)
    c = sub.add_parser("crop")
    c.add_argument("dir", help="directory of photos (HEIC/JPG/PNG)")
    c.add_argument("--port", type=int, default=8000)
    c.set_defaults(fn=crop)
    args = p.parse_args()
    if args.set:
        use_set(args.set)
    args.fn(args)


if __name__ == "__main__":
    main()
