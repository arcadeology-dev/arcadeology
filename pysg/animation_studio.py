"""Animations of a dense capture (VRAM at every frame): proposals found automatically, and animations the user makes.

- Proposals: the cycles, actions, part cycles and one-shot animations that `animations.collect` finds in the whole
  capture, each with its reasons for doubt (`animations.FLAG_*`; none = reliable).
- Guided: the user clicks an object on one frame; the object is followed through the capture and its poses are
  listed in order with their durations (`track_poses`); the user keeps the poses that make the animation and
  `export_animation` writes it: an animated PNG with the game's timing, a strip with the durations and a JSON.

Output of a session, all in <root>/<set>/animations/<session>/:
    proposals/   (replaced at each run) <kind>/NNN.png, sheet_<kind>.png, report.json
    tracks/<frame>_<x>_<y>/   pose_NNN.png, track.json
    custom/      <name>.png (animated), <name>_strip.png, <name>.json
Neo Geo and CPS-2 sessions (the objects come from `neogeo_animations` / `cps2_animations`).
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path

import numpy as np

from . import animations as anim
from .i18n import tr

KINDS = ("cycles", "actions", "part_cycles", "one_shots")
PROPOSALS, TRACKS, CUSTOM = "proposals", "tracks", "custom"
TRACK_FILE, REPORT_FILE = "track.json", "report.json"
DEFAULT_FPS = 60.0


REPLAY_MAX_DIFFERING = 0.1     # share of compared frames allowed to differ (a few transient bytes were seen)


def replay_differences(original: Path, copy: Path) -> tuple[int, list[int], int | None]:
    """Compares a session played again (a stretch of an automatic tour) with the original on the frames both
    saved: their sprites (Neo Geo video RAM, CPS-2 object RAM). Returns how many frames were compared, the frame
    indexes that differ and the last frame index compared."""
    from .boards import capcom_cps2 as cps2
    from .session import Session, share_has_frame

    first = Session.load(original)
    second = Session.load(copy)
    pairs = []
    for tag in cps2.OBJECT_RAM_SHARES:
        if first.has_share(tag) and second.has_share(tag):
            pairs.append((first.share_frames(tag), second.share_frames(tag)))
    if not pairs and first.has_item("videoram") and second.has_item("videoram"):
        pairs.append((first.item_frames("videoram"), second.item_frames("videoram")))
    if not pairs:
        return 0, [], None
    compared, differing, last = 0, [], None
    for index in range(min(min(len(a), len(b)) for a, b in pairs)):
        if all(share_has_frame(a, index) and share_has_frame(b, index) for a, b in pairs):
            compared += 1
            last = index
            if any(not np.array_equal(np.asarray(a[index]), np.asarray(b[index])) for a, b in pairs):
                differing.append(index)
    return compared, differing, last


def same_game(compared: int, differing: list[int], last_compared: int | None) -> bool:
    """A game played again is the same when its frames match up to the end: two games that diverge never match
    again, while a frame or two can differ by a few bytes (sprite lists the game had not written yet)."""
    if not differing:
        return True
    return differing[-1] != last_compared and len(differing) <= REPLAY_MAX_DIFFERING * compared


def require_dense(session) -> None:
    """Animations need the sprites of every frame: a stretch captured with -ShareEvery 1 (Neo Geo or CPS-2)."""
    from . import cps2_animations as cps2a
    from .boards import snk_neogeo as ng

    if cps2a.is_cps2_session(session):
        missing = cps2a.missing_data(session)
        if missing:
            raise SystemExit(tr("{session}: CPS-2 data missing {items}; capture with the updated plugin").format(
                session=session.path, items=', '.join(missing)))
        if not cps2a.dense(session):
            raise SystemExit(tr("{session}: animations need the object RAM of every frame (capture with "
                                "-ShareEvery 1)").format(session=session.path))
        return
    missing = [tag for tag in ng.SESSION_ITEMS if not session.has_item(tag)]
    if missing:
        raise SystemExit(tr("{session}: Neo Geo data missing {items}; capture with the updated plugin").format(
            session=session.path, items=', '.join(missing)))
    video = next((item for item in session.manifest.get("frame_items", []) if item["tag"] == "videoram"), {})
    if video.get("every", 1) != 1:
        raise SystemExit(tr("{session}: animations need the VRAM of every frame (capture with -ShareEvery 1)")
                         .format(session=session.path))


def session_objects(session):
    """The objects of a dense session (checked), for its hardware family."""
    require_dense(session)
    from . import cps2_animations as cps2a

    if cps2a.is_cps2_session(session):
        return cps2a.Cps2Objects(session)
    from .neogeo_animations import NeoGeoObjects

    return NeoGeoObjects(session)


def session_folder(session, output_root: Path) -> Path:
    return Path(output_root) / str(session.manifest.get("setname")) / "animations" / session.path.name


def session_folder_for(output_root: Path, setname: str, session_name: str) -> Path:
    """`session_folder` from names, without loading the session."""
    return Path(output_root) / setname / "animations" / session_name


def screen_size(session) -> tuple[int, int] | None:
    screen = session.manifest.get("screen") or {}
    return (int(screen["width"]), int(screen["height"])) if screen.get("width") else None


def safe_name(name: str) -> str:
    """A file name in plain ASCII."""
    name = re.sub(r"[^A-Za-z0-9_+-]+", "_", name.strip()).strip("_")
    return name or "animation"


def feet_offsets(images: list[np.ndarray]) -> list[tuple[int, int]]:
    """Each pose placed with the bottom centre of its box on a common point (the feet)."""
    return [(-image.shape[1] // 2, -image.shape[0]) for image in images]


def picture_key(image: np.ndarray) -> str:
    return hashlib.sha1(image.tobytes() + bytes(str(image.shape), "ascii")).hexdigest()


STRIP_COLUMNS = 16


def save_strips(path: Path, animations: list[tuple[str, list[np.ndarray], list[int]]], title: str, fps: float,
                scale: int) -> None:
    """One row per animation (label, poses, durations; continued on rows marked "+" past STRIP_COLUMNS poses),
    each pose captioned with its duration in frames."""
    from .__main__ import save_sheet_pages
    from .layout import Cell, Panel, Sheet

    columns = min(STRIP_COLUMNS, max(len(images) for _, images, _ in animations))
    cells, labels = [], []
    for label, images, durations in animations:
        for first in range(0, len(images), columns):
            row = [Cell(image, caption=f"{duration}f")
                   for image, duration in zip(images[first:first + columns], durations[first:first + columns])]
            cells += row + [Cell(None)] * (columns - len(row))
            labels.append(label if first == 0 else "+")
    legend = [f"{len(animations)} animation(s); captions = duration in frames ({fps:g} per second)."]
    if len(animations) > 1:
        legend.append("Animated PNG of each row in the folder of the same name.")
    sheet = Sheet([Panel(cells, columns, 0, 0, title=title, row_labels=labels, variable_cells=True,
                         hide_empty=True)], legend=legend, scale=scale)
    save_sheet_pages(sheet, path.parent, path.name)


# ------------------------------------------------------------------------------------------------------- proposals
def find_proposals(session, output_root: Path, scale: int = 2, fps: float = DEFAULT_FPS, limit: int = 200,
                   min_count: int = 1) -> dict[str, int]:
    """The animations found automatically in a dense session, written to <session folder>/proposals (replaced).
    Returns how many of each kind."""
    objects = session_objects(session)
    label = tr("Animations · {session}: frames").format(session=session.path.name)
    results = anim.collect(objects.iter_frames(label=label), screen_size(session))
    found: dict[str, dict] = {kind: {} for kind in KINDS}
    seen: dict[str, str] = {}               # pictures of an animation -> the kind that has it (no copy elsewhere)
    # a part that moves while the rest of the entity stands still (the torso breathing over still legs) makes a
    # part cycle with the same timing as the whole entity's cycle: the same animation, shown once
    whole_timing = {(a.durations, a.count, a.example[0][0]) for a in results["cycles"] if a.example}
    for kind in KINDS:
        for animation in results[kind][:limit]:
            if animation.count < min_count or len(animation.example) < 2:
                continue
            if kind == "part_cycles" and (animation.durations, animation.count, animation.example[0][0]) in whole_timing:
                continue
            images = [objects.render(item.pattern, index) for index, item in animation.example]
            if anim.too_small(images):
                continue
            poses = [picture_key(image) for image in images]
            if kind in ("cycles", "part_cycles"):  # a cycle is the same whatever pose it starts from
                start = min(range(len(poses)), key=lambda k: poses[k:] + poses[:k])
                poses = poses[start:] + poses[:start]
            key = hashlib.sha1("".join(poses).encode()).hexdigest()
            if seen.get(key, kind) != kind:     # a part cycle that is the whole entity's cycle
                continue
            if key in found[kind]:
                found[kind][key]["count"] += animation.count
                continue
            seen[key] = kind
            flags = set(animation.flags)
            # explosions and debris end in pieces by nature: for them, most of the poses
            if anim.fused(images, 0.5 if kind == "one_shots" else 0.0):
                flags.add(anim.FLAG_FUSED)
            found[kind][key] = {"animation": animation, "images": images, "count": animation.count,
                                "flags": flags}
    for kind in KINDS:
        found[kind] = merge_near_duplicates(found[kind], cycle=kind in ("cycles", "part_cycles"))
    output = session_folder(session, output_root) / PROPOSALS
    if output.is_dir():
        shutil.rmtree(output)
    output.mkdir(parents=True)
    setname = str(session.manifest.get("setname"))
    report = {"setname": setname, "session": session.path.name, "fps": fps, "scale": scale}
    counts = {}
    for kind in KINDS:
        entries = sorted(found[kind].values(),
                         key=lambda entry: (not anim.reliable(entry["flags"]), -len(set(entry["animation"].patterns)),
                                            -entry["count"]))
        report[kind] = []
        counts[kind] = len(entries)
        strips = []
        for number, entry in enumerate(entries, 1):
            animation, images = entry["animation"], entry["images"]
            durations = list(animation.durations[:len(images)])
            name = f"{number:03d}"
            anim.save_apng(output / kind / f"{name}.png", images, durations, feet_offsets(images), fps, scale)
            report[kind].append({
                "file": f"{kind}/{name}.png", "poses": len(images), "durations": durations,
                "count": entry["count"], "first_frame": int(animation.example[0][0]) + 1,
                "flags": [flag for flag in anim.FLAGS if flag in entry["flags"]],
                "reliable": anim.reliable(entry["flags"]),
            })
            strips.append((name, images, durations))
        if entries:
            save_strips(output / f"sheet_{kind}.png", strips, f"{setname.upper()} {kind.replace('_', ' ').upper()}",
                        fps, scale)
    (output / REPORT_FILE).write_text(json.dumps(report, indent=2), encoding="utf-8")
    return counts


def merge_near_duplicates(entries: dict, cycle: bool) -> dict:
    """The same animation with small differences (mirrored, another first pose, a few pixels apart) is kept once:
    the most seen, with the counts added up and the FLAG_MERGED reason."""
    kept: list[dict] = []
    for key, entry in sorted(entries.items(), key=lambda item: -item[1]["count"]):
        poses = [anim.trimmed(image) for image in entry["images"]]
        twin = next((other for other in kept if anim.near_duplicate_trimmed(other["trimmed"], poses, cycle)), None)
        if twin is None:
            kept.append({**entry, "key": key, "trimmed": poses})
        else:
            twin["count"] += entry["count"]
            twin["flags"].add(anim.FLAG_MERGED)
    for entry in kept:
        del entry["trimmed"]
    return {entry.pop("key"): entry for entry in kept}


def load_proposals(folder: Path) -> dict | None:
    """The report of <session folder>/proposals, or None."""
    path = Path(folder) / PROPOSALS / REPORT_FILE
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ----------------------------------------------------------------------------------------------------------- guided
def track_poses(session, frame: int, x: int, y: int, output_root: Path) -> Path:
    """Follow the object under (x, y) on `frame` (frame number as in the screenshots, from 1) and write its poses:
    <session folder>/tracks/<frame>_<x>_<y>/pose_NNN.png (one per distinct picture, unscaled) and track.json with
    the runs [{pose, frames, first}] in time order. Returns the track.json path."""
    objects = session_objects(session)
    label = tr("Animations · {session}: frames").format(session=session.path.name)
    frames = objects.iter_frames(label=label)
    # frame N is index N - 1; its screenshot shows the sprites of `shot_lag` frames before (Neo Geo: the VRAM read
    # at the end of the frame before; CPS-2: the object RAM of two frames before)
    shown = 1 + objects.shot_lag
    index = frame - shown
    track = anim.picked_track(frames, index, x, y)
    if not track:
        raise SystemExit(tr("No object at {x},{y} on frame {frame}").format(x=x, y=y, frame=frame))
    folder = session_folder(session, output_root) / TRACKS / f"{frame}_{x}_{y}"
    if folder.is_dir():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    poses: dict[str, int] = {}
    pose_list, runs = [], []
    items = dict(track)
    from PIL import Image

    for pattern, count, first, last in anim.runs([(i, item.pattern) for i, item in track]):
        image = objects.render(pattern, first)
        key = picture_key(image)
        if key not in poses:
            poses[key] = len(pose_list)
            name = f"pose_{len(pose_list):03d}.png"
            Image.fromarray(argb_to_rgba(image), "RGBA").save(folder / name)
            pose_list.append({"file": name, "width": int(image.shape[1]), "height": int(image.shape[0])})
        box = items[first]
        runs.append({"pose": poses[key], "frames": count, "first": first + shown, "x": box.x, "y": box.y,
                     "w": box.w, "h": box.h})
    data = {"setname": session.manifest.get("setname"), "session": session.path.name, "frame": frame, "x": x, "y": y,
            "screen": screen_size(session), "poses": pose_list, "runs": runs}
    (folder / TRACK_FILE).write_text(json.dumps(data, indent=2), encoding="utf-8")
    return folder / TRACK_FILE


def argb_to_rgba(image: np.ndarray) -> np.ndarray:
    return np.stack([(image >> 16) & 255, (image >> 8) & 255, image & 255, image >> 24], -1).astype(np.uint8)


def rgba_to_argb(rgba: np.ndarray) -> np.ndarray:
    rgba = rgba.astype(np.uint32)
    return (rgba[..., 3] << 24) | (rgba[..., 0] << 16) | (rgba[..., 1] << 8) | rgba[..., 2]


def load_track(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def export_animation(track_file: Path, runs: list[int], name: str, scale: int = 2, fps: float = DEFAULT_FPS
                     ) -> list[Path]:
    """The animation made of the chosen runs of a track (indexes into track.json "runs", in that order): written
    to <session folder>/custom/<name>.png (animated, the game's timing), <name>_strip.png and <name>.json.
    Returns the written files."""
    from PIL import Image

    track_file = Path(track_file)
    data = load_track(track_file)
    if not runs:
        raise ValueError(tr("No pose chosen"))
    chosen = [data["runs"][number] for number in runs]
    images = [rgba_to_argb(np.asarray(Image.open(track_file.parent / data["poses"][run["pose"]]["file"])
                                      .convert("RGBA"))) for run in chosen]
    durations = [int(run["frames"]) for run in chosen]
    output = track_file.parent.parent.parent / CUSTOM
    name = safe_name(name)
    animated = output / f"{name}.png"
    anim.save_apng(animated, images, durations, feet_offsets(images), fps, scale)
    strip = output / f"{name}_strip.png"
    save_strips(strip, [(name, images, durations)], f"{str(data.get('setname', '')).upper()} {name}", fps, scale)
    info = {"name": name, "setname": data.get("setname"), "session": data.get("session"), "fps": fps,
            "scale": scale, "anchor": "feet (bottom centre of each pose)",
            "poses": [{"frames": run["frames"], "first_frame": run["first"], "width": int(image.shape[1]),
                       "height": int(image.shape[0])} for run, image in zip(chosen, images)],
            "track": str(track_file.parent.name)}
    (output / f"{name}.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    return [animated, strip, output / f"{name}.json"]


GIF_TICK_MS = 10        # GIF delays are in hundredths of a second
GIF_MIN_MS = 20         # browsers show shorter delays as 100 ms


def gif_delays(durations: list[int], fps: float) -> list[int]:
    """Delays (ms) of the GIF frames for durations in game frames: rounded to the GIF's 10 ms steps carrying the
    error over, so the whole animation keeps its real length (at least 20 ms a frame)."""
    delays, wanted, given = [], 0.0, 0
    for frames in durations:
        wanted += frames * 1000.0 / fps
        delay = max(GIF_MIN_MS, int(round((wanted - given) / GIF_TICK_MS)) * GIF_TICK_MS)
        delays.append(delay)
        given += delay
    return delays


def save_gif(path: Path, frames: list[np.ndarray], durations: list[int], fps: float = DEFAULT_FPS) -> Path:
    """An animated GIF of RGBA frames (same size) with the game's timing: one palette for all frames (sprites use
    few colours), transparent where the frames are, looping."""
    from PIL import Image

    if not frames:
        raise ValueError(tr("No frames to save"))
    alpha = [frame[..., 3] >= 128 for frame in frames]
    opaque = np.concatenate([frame[..., :3][mask] for frame, mask in zip(frames, alpha)] or [np.zeros((1, 3))])
    if not len(opaque):
        opaque = np.zeros((1, 3), dtype=np.uint8)
    strip = Image.fromarray(opaque.reshape(1, -1, 3).astype(np.uint8), "RGB")
    palette_image = strip.quantize(colors=255, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    palette = (palette_image.getpalette() or [])[:255 * 3]
    palette += [0] * (256 * 3 - len(palette))
    palette_image.putpalette(palette)
    images = []
    for frame, mask in zip(frames, alpha):
        indexed = Image.fromarray(np.ascontiguousarray(frame[..., :3]), "RGB").quantize(
            palette=palette_image, dither=Image.Dither.NONE)
        pixels = np.asarray(indexed).copy()
        pixels[~mask] = 255
        image = Image.fromarray(pixels, "P")
        image.putpalette(palette)
        images.append(image)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    images[0].save(path, save_all=True, append_images=images[1:], duration=gif_delays(durations, fps), loop=0,
                   transparency=255, disposal=2, optimize=False)
    return path
