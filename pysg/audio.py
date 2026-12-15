"""Post-processing delle tracce registrate dal sound test (mame_probe/soundtest.lua).

- Effetti (file 'sfx_*'): taglio del silenzio iniziale e finale.
- Musiche (file 'music_*'): se il brano finisce, taglio del silenzio; se si ripete, individua il giro confrontando
  l'inviluppo del volume (finestre da 50 ms) con se' stesso spostato, e tiene intro + 2 giri + 5 s di sfumatura.
- Guadagno unico per tutte le tracce (picco massimo globale a -1 dBFS): i rapporti di volume restano quelli originali.
- The recorded channels are kept (stereo stays stereo, e.g. CPS-2 QSound); silence, loop and peak analysis use the
  mono mix.
"""
from __future__ import annotations

import json
import wave
from pathlib import Path

import numpy as np

WIN = 0.05            # s, finestra dell'inviluppo
SILENCE = 40          # ampiezza (int16) sotto cui un campione e' considerato silenzio
PAD = 0.25            # s di margine dopo l'ultimo suono
FADE = 5.0            # s di sfumatura finale per i brani in loop
MIN_LOOP = 6.0        # s, giro minimo plausibile
MIN_OVERLAP = 20.0    # s, sovrapposizione minima per confrontare un giro con il successivo
DIVISOR_TOLERANCE = 0.06  # spectral correlation a fraction of the loop may lose at each multiple and still count


def read_wav(path: Path):
    """Samples as float32 array (frames, channels) and the sample rate."""
    with wave.open(str(path)) as w:
        rate, ch, n = w.getframerate(), w.getnchannels(), w.getnframes()
        a = np.frombuffer(w.readframes(n), dtype=np.int16).reshape(-1, ch)
    return a.astype(np.float32), rate


def remove_dc(a: np.ndarray) -> np.ndarray:
    """Silence at a constant level other than 0 (MAME's Mega Drive YM2612 rests around +250): the most frequent
    sample value of each channel is its rest level, and it becomes 0, so silence is found and trimmed as for the
    other boards. Recordings that rest at 0 (CPS-2, Neo Geo...) are not touched."""
    if a.ndim == 1:
        return remove_dc(a[:, None])[:, 0]
    out = a
    for channel in range(a.shape[1]):
        values = np.round(a[:, channel]).astype(np.int64) + 32768
        if not len(values):
            continue
        rest = int(np.bincount(values, minlength=65536).argmax()) - 32768
        if abs(rest) > SILENCE:
            if out is a:
                out = a.copy()
            out[:, channel] -= rest
    return out


def mono(a: np.ndarray) -> np.ndarray:
    return a.mean(axis=1) if a.ndim == 2 else a


def write_wav(path: Path, a: np.ndarray, rate: int):
    if a.ndim == 1:
        a = a[:, None]
    a = np.clip(np.round(a), -32768, 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(a.shape[1])
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(a.tobytes())


def sound_bounds(a: np.ndarray, rate: int):
    loud = np.abs(a) > SILENCE
    if loud.ndim == 2:
        loud = loud.any(axis=1)
    idx = np.nonzero(loud)[0]
    if len(idx) == 0:
        return None
    return max(0, idx[0] - int(0.01 * rate)), min(len(a), idx[-1] + int(PAD * rate))


def envelope(a: np.ndarray, rate: int) -> np.ndarray:
    a = mono(a)
    w = int(WIN * rate)
    n = len(a) // w
    return np.sqrt((a[: n * w].reshape(n, w) ** 2).mean(axis=1))


def spectrogram(a: np.ndarray, rate: int) -> np.ndarray:
    """Log band energies per WIN window (48 bands): finer than the volume envelope, it tells a repeated phrase with
    different notes from a true repeat."""
    a = mono(a)
    n = int(WIN * rate)
    frames = len(a) // n
    spec = np.abs(np.fft.rfft(a[: frames * n].reshape(frames, n) * np.hanning(n), axis=1))
    return np.log1p(np.stack([band.mean(axis=1) for band in np.array_split(spec, 48, axis=1)], axis=1))


def spectral_correlation(spectrum: np.ndarray, lag: int, start: int) -> float:
    """Best correlation of the spectrum with itself shifted by lag (+-2 windows), from window `start`."""
    best = -1.0
    for shift in range(max(1, lag - 2), lag + 3):
        x, y = spectrum[start: len(spectrum) - shift], spectrum[start + shift:]
        if len(x) < 2:
            continue
        x, y = x - x.mean(axis=0), y - y.mean(axis=0)
        denominator = np.sqrt((x * x).sum() * (y * y).sum())
        if denominator > 0:
            best = max(best, float((x * y).sum() / denominator))
    return best


def shortest_periodic_lag(spectrum: np.ndarray, lag: int, start: int, min_lag: int) -> int:
    """A long recording can make a multiple of the loop score best. A fraction lag/d is the real loop only if the
    music repeats at every multiple k*lag/d (k = 1..d-1) about as well as at lag: a phrase that merely comes back
    inside a longer loop fails at some multiple (19xx Target 1: 26.65 s repeats, 53.3 s does not -> loop 160 s;
    Score ranking: 55.35 s and 110.7 s both repeat -> loop 55.35 s, as found independently in a shorter recording)."""
    reference = spectral_correlation(spectrum, lag, start)
    for divisor in range(8, 1, -1):
        if round(lag / divisor) < min_lag:
            continue
        if all(
            spectral_correlation(spectrum, round(k * lag / divisor), start) >= reference - DIVISOR_TOLERANCE
            for k in range(1, divisor)
        ):
            return round(lag / divisor)
    return lag


def find_loop(env: np.ndarray, spectrum: np.ndarray | None = None):
    """Ritorna (intro, giro) in finestre, oppure None. Giro = lag con correlazione massima dell'inviluppo con se' stesso
    (preferendo il lag piu' corto tra quelli quasi ottimi, per evitare i multipli; con `spectrum`, anche le frazioni
    periodiche del lag, vedi shortest_periodic_lag); intro = primo offset da cui una finestra lunga un giro si ripete."""
    n = len(env)
    min_lag = int(MIN_LOOP / WIN)
    start = n // 4                       # ignora l'inizio: un'introduzione lunga abbasserebbe la correlazione
    min_overlap = int(MIN_OVERLAP / WIN)  # almeno questa sovrapposizione per confrontare due giri
    best = []
    for lag in range(min_lag, n - start - min_overlap):
        x, y = env[start: n - lag], env[start + lag:]
        if x.std() == 0 or y.std() == 0:
            continue
        best.append((float(np.corrcoef(x, y)[0, 1]), lag))
    if not best:
        return None
    top = max(c for c, _ in best)
    if top < 0.9:
        return None
    lag = min(l for c, l in best if c >= top - 0.01)
    by_lag = {l: c for c, l in best}
    if spectrum is not None:
        lag = shortest_periodic_lag(spectrum, lag, start, min_lag)
    top = by_lag.get(lag, top)
    # introduzione: primo offset da cui una finestra lunga un giro (o quanto resta) si ripete con qualita' simile al giro
    intro = 0
    for o in range(0, max(1, n - lag - min_overlap)):
        w = min(lag, n - lag - o)
        x, y = env[o:o + w], env[o + lag:o + lag + w]
        if x.std() > 0 and y.std() > 0 and np.corrcoef(x, y)[0, 1] >= top - 0.02:
            intro = o
            break
    return intro, lag, top


def merge_chunks(raw_dir: Path) -> int:
    """Ricompone i blocchi 'chunks/<traccia>.wav.partNNN.wav' (registrazione con interruzione anticipata) in
    '<traccia>.wav' nella cartella grezza. Ritorna il numero di tracce ricomposte."""
    cdir = raw_dir / "chunks"
    if not cdir.exists():
        return 0
    groups = {}
    for f in sorted(cdir.glob("*.part*.wav")):
        groups.setdefault(f.name.rsplit(".part", 1)[0], []).append(f)
    for name, parts in groups.items():
        data, rate = [], None
        for f in sorted(parts):
            a, rate = read_wav(f)
            data.append(a)
        write_wav(raw_dir / name, np.concatenate(data), rate)
    return len(groups)


def process(raw_dir: Path, out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    merge_chunks(raw_dir)
    results, clips = {}, {}
    for f in sorted(raw_dir.glob("*.wav")):
        a, rate = read_wav(f)
        a = remove_dc(a)
        b = sound_bounds(a, rate)
        if b is None:
            results[f.name] = {"status": "silent (skipped)"}
            continue
        a = a[b[0]:]
        info = {}
        if f.name.startswith("music_"):
            env = envelope(a, rate)
            tail = sound_bounds(a, rate)
            ends = tail is not None and (len(a) - tail[1]) / rate > 3.0
            lp = None if ends else find_loop(env, spectrogram(a, rate))
            if lp:
                intro, lag, corr = lp
                cut = int((intro + 2 * lag) * WIN * rate)
                end = min(len(a), cut + int(FADE * rate))
                a = a[:end].copy()
                fade_len = min(int(FADE * rate), len(a) - cut) if len(a) > cut else min(int(FADE * rate), len(a))
                start = len(a) - fade_len
                a[start:] *= np.linspace(1.0, 0.0, fade_len)[:, None]
                info = {"type": "loop", "intro_s": round(intro * WIN, 2), "loop_s": round(lag * WIN, 2),
                        "loop_correlation": round(corr, 3)}
            else:
                a = a[: sound_bounds(a, rate)[1]].copy()
                info = {"type": "ends" if ends else "no loop found (kept until last sound)"}
                if not ends and len(a) > 20 * rate:
                    # brano lungo che non si ripete in modo riconoscibile: sfumatura finale per evitare un taglio netto
                    fl = int(FADE * rate)
                    a[-fl:] *= np.linspace(1.0, 0.0, fl)[:, None]
                    info["type"] = "no loop found (full recording, faded out)"
        else:
            a = a[: sound_bounds(a, rate)[1]]
            info = {"type": "sfx"}
        clips[f.name] = (a, rate)
        info["duration_s"] = round(len(a) / rate, 2)
        info["channels"] = int(a.shape[1])
        results[f.name] = info
    peak = max(float(np.abs(a).max()) for a, _ in clips.values())
    gain = (32767 * 10 ** (-1 / 20)) / peak if peak > 0 else 1.0
    for name, (a, rate) in clips.items():
        write_wav(out_dir / name, a * gain, rate)
    report = {"gain": round(gain, 3), "tracks": results}
    (out_dir / "audio_report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    return report
