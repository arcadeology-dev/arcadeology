"""Group scanned sound effects for listening (first used on Metal Slug, see CLAUDE.md "Audio — Neo Geo").

A scan records every free sound code as `sfx_NNN.wav` (no name: the M1 lists do not name the effects). After
`pysg audio`:
- the silent codes are dropped from the track list (the report marks them "silent (skipped)");
- duplicates (RMS envelope in 10 ms windows correlated > 0.97 within ±5 windows, spectrum > 0.95) keep the lowest
  code; the copies move to <audio>/duplicati and their codes go in the report (`same_as_codes`);
- each unique effect is renamed `sfx_<group>_<code>[_xN].wav` by duration and spectral flatness:
  1_short < 1 s, 2_medium < 3 s, 3_long_tonal (flatness < 0.1), 4_long_noisy; _xN = N codes, same sound;
- the track list keeps the other lines and gets the unique effects with their new names (next extraction: same
  names, no silent or duplicate codes recorded again).
Named tracks (music, listed effects, effects the user renamed) are never touched.
"""
from __future__ import annotations

import json
import re
import wave
from pathlib import Path

import numpy as np

from .i18n import tr

SCANNED_RE = re.compile(r"^sfx_(\d{3})\.wav$")
DUPLICATES_DIR = "duplicati"
ENVELOPE_CORRELATION = 0.97
SPECTRUM_SIMILARITY = 0.95
MAX_LAG_WINDOWS = 5


def _mono(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path)) as source:
        rate, channels = source.getframerate(), source.getnchannels()
        samples = np.frombuffer(source.readframes(source.getnframes()), np.int16)
    return samples.reshape(-1, channels).astype(float).mean(axis=1), rate


def features(path: Path) -> dict:
    """Duration, spectral flatness (0 = tonal, 1 = noise), 10 ms RMS envelope and normalised spectrum."""
    samples, rate = _mono(path)
    head = samples[: rate * 2] if len(samples) >= 2048 else np.pad(samples, (0, 2048 - len(samples)))
    frames = np.lib.stride_tricks.sliding_window_view(head, 2048)[::1024] * np.hanning(2048)
    spectrum = np.abs(np.fft.rfft(frames, axis=1)) + 1e-9
    flatness = float(np.mean(np.exp(np.log(spectrum).mean(axis=1)) / spectrum.mean(axis=1)))
    hop = max(1, rate // 100)
    envelope = np.sqrt(np.add.reduceat(samples ** 2, np.arange(0, len(samples), hop)) / hop)
    whole = np.abs(np.fft.rfft(samples[:rate], 8192))[:2000]
    return {
        "duration": len(samples) / rate,
        "flatness": flatness,
        "envelope": envelope,
        "spectrum": whole / (np.linalg.norm(whole) + 1e-9),
    }


def same_sound(a: dict, b: dict) -> bool:
    ea, eb = a["envelope"], b["envelope"]
    if abs(len(ea) - len(eb)) > 0.1 * max(len(ea), len(eb)) + 5:
        return False
    if float(a["spectrum"] @ b["spectrum"]) <= SPECTRUM_SIMILARITY:
        return False
    length = min(len(ea), len(eb))
    for lag in range(-MAX_LAG_WINDOWS, MAX_LAG_WINDOWS + 1):
        x = ea[max(0, lag):length + min(0, lag)]
        y = eb[max(0, -lag):length - max(0, lag)]
        size = min(len(x), len(y))
        x, y = x[:size], y[:size]
        if size > 3 and x.std() > 0 and y.std() > 0 and np.corrcoef(x, y)[0, 1] > ENVELOPE_CORRELATION:
            return True
    return False


# listening groups in file names: language-neutral (the same names in every interface language)
GROUP_LABELS = ("1_short", "2_medium", "3_long_tonal", "4_long_noisy")
OLD_GROUP_LABELS = {"1_brevi": "1_short", "2_medi": "2_medium", "3_lunghi_tonali": "3_long_tonal",
                    "4_lunghi_rumorosi": "4_long_noisy"}       # names used until 2026-12-03


def group_label(feature: dict) -> str:
    if feature["duration"] < 1.0:
        return GROUP_LABELS[0]
    if feature["duration"] < 3.0:
        return GROUP_LABELS[1]
    return GROUP_LABELS[2] if feature["flatness"] < 0.1 else GROUP_LABELS[3]


def neutral_group_name(name: str) -> str:
    """`sfx_2_medi_160.wav` -> `sfx_2_medium_160.wav` (old Italian group names); other names unchanged."""
    for old, new in OLD_GROUP_LABELS.items():
        prefix = f"sfx_{old}_"
        if name.startswith(prefix):
            return f"sfx_{new}_" + name[len(prefix):]
    return name


def group_effects(audio_dir: Path, tracks_file: Path, log=print) -> dict:
    """Apply the grouping to an extracted audio folder and its track list; returns a summary."""
    report_path = audio_dir / "audio_report.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    tracks = report.get("tracks", {})
    lines = [line for line in tracks_file.read_text(encoding="ascii").splitlines() if line.strip()]
    scanned = {}
    for line in lines:
        fields = line.split("|")
        if len(fields) >= 3 and SCANNED_RE.match(fields[1].strip()):
            scanned[fields[1].strip()] = fields
    if not scanned:
        return {"status": "nothing to group"}
    sounding = [name for name in sorted(scanned) if (audio_dir / name).is_file() and "duration_s" in tracks.get(name, {})]
    measured = {name: features(audio_dir / name) for name in sounding}
    groups: list[list[str]] = []
    for name in sounding:
        for group in groups:
            if same_sound(measured[group[0]], measured[name]):
                group.append(name)
                break
        else:
            groups.append([name])
    renamed: dict[str, str] = {}
    (audio_dir / DUPLICATES_DIR).mkdir(exist_ok=True)
    summary: dict[str, int] = {}
    for group in groups:
        keep, *copies = group
        code = int(SCANNED_RE.match(keep).group(1))
        label = group_label(measured[keep])
        new_name = f"sfx_{label}_{code:03d}{f'_x{len(group)}' if copies else ''}.wav"
        # replace(): an earlier extraction into the same folder left files with these names
        (audio_dir / keep).replace(audio_dir / new_name)
        tracks[new_name] = {**tracks.pop(keep), "same_as_codes": [int(SCANNED_RE.match(c).group(1)) for c in copies]}
        for copy in copies:
            (audio_dir / copy).replace(audio_dir / DUPLICATES_DIR / copy)
        renamed[keep] = new_name
        summary[label] = summary.get(label, 0) + 1
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    kept = [line for line in lines if line.split("|")[1].strip() not in scanned]
    unique = sorted(
        (renamed[name], scanned[name]) for name in renamed
    )
    kept += ["|".join([fields[0], new_name, *fields[2:]]) for new_name, fields in unique]
    tracks_file.write_text("\n".join(kept) + "\n", encoding="ascii")
    result = {"status": "grouped", "scanned": len(scanned), "sounding": len(sounding), "unique": len(groups),
              "groups": summary}
    log(tr("effects: {scanned} codes scanned, {sounding} make a sound, {unique} unique; {groups}").format(
        scanned=len(scanned), sounding=len(sounding), unique=len(groups),
        groups=", ".join(f"{label} {count}" for label, count in sorted(summary.items()))))
    return result
