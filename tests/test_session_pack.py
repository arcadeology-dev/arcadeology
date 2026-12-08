import environment  # noqa: F401  (Italian texts, fixture game profiles: see tests/environment.py)
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from pysg import session_pack
from pysg.session import Session, SparseShareFrames, DedupedFrames
from pysg.session_pack import PackedRows, pack_session, session_is_packed, write_rows


def frames_like_video(rows: int, size: int, seed: int = 1) -> np.ndarray:
    """Rows that change a little from one to the next, like video memory."""
    rng = np.random.default_rng(seed)
    data = np.empty((rows, size), np.uint8)
    current = rng.integers(0, 256, size, dtype=np.uint8)
    for row in range(rows):
        changed = rng.integers(0, size, max(1, size // 50))
        current[changed] = rng.integers(0, 256, len(changed), dtype=np.uint8)
        data[row] = current
    return data


def write_session(path: Path) -> None:
    """A synthetic session with every kind of file the plugin writes."""
    path.mkdir(parents=True)
    (path / "regions").mkdir()
    (path / "shots").mkdir()
    nframes, width, height = 23, 6, 4
    rng = np.random.default_rng(7)
    frames_like_video(nframes, 96, 2).tofile(path / "share_vram.bin")
    frames_like_video(5, 64, 3).tofile(path / "share_obj.bin")                       # sparse: every 5 from 3
    frames_like_video(nframes, 40, 4)[:7].tofile(path / "item_pal.bin")             # 7 unique blocks
    rng.integers(0, 7, nframes, dtype="<u4").tofile(path / "item_pal.idx")
    frames_like_video(3, 128, 5).tofile(path / "sampled_share_gfx.bin")
    np.arange(nframes, dtype=np.uint8).tofile(path / "read_level.bin")              # small value: stays raw
    np.arange(nframes, dtype="<u2").tofile(path / "item_mode.bin")
    rng.integers(0, 256, 300, dtype=np.uint8).tofile(path / "regions" / "gfx.bin")
    palettes = rng.integers(0, 2**32, (4, 16), dtype=np.uint64).astype("<u4")
    palettes.tofile(path / "palettes.bin")
    frames = []
    for number in range(1, nframes + 1):
        frame = {"frame": number, "pal": number % 4}
        if number % 10 == 0:
            argb = rng.integers(0, 2**24, (height, width), dtype=np.uint64).astype("<u4") | np.uint32(0xFF000000)
            if number == 20:
                argb[0, 0] = 0x12345678          # one pixel with alpha: kept as RGBA
            argb.tofile(path / "shots" / f"{number}.argb")
            frame["shot"] = f"shots/{number}.argb"
        frames.append(frame)
    (path / "frames.jsonl").write_text("".join(json.dumps(f) + "\n" for f in frames), encoding="utf-8")
    # a screenshot frames.jsonl does not name (an earlier capture in the same folder)
    rng.integers(0, 2**32, (height, width), dtype=np.uint64).astype("<u4").tofile(path / "shots" / "15.argb")
    manifest = {
        "setname": "test", "palette_entries": 16, "screen": {"width": width, "height": height},
        "regions": [{"tag": ":gfx", "file": "regions/gfx.bin"}],
        "frame_shares": [{"tag": ":vram", "file": "share_vram.bin", "size": 96},
                         {"tag": ":obj", "file": "share_obj.bin", "size": 64, "every": 5, "phase": 3}],
        "frame_items": [{"tag": "pal", "file": "item_pal.bin", "size": 40, "index_file": "item_pal.idx"},
                        {"tag": "mode", "file": "item_mode.bin", "size": 2}],
        "sampled_frame_shares": [{"tag": ":gfx", "file": "sampled_share_gfx.bin", "size": 128, "frames": [5, 10, 15]}],
        "frame_reads": [{"tag": "level", "file": "read_level.bin", "size": 1}],
    }
    (path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def snapshot(session: Session) -> dict:
    """Everything the engine can read from a session, as plain arrays."""
    obj = session.share_frames(":obj")
    pal = session.item_frames("pal")
    sample_frames, samples = session.sampled_share_frames(":gfx")
    return {
        "vram": np.array(session.share_frames(":vram")),
        "obj": [(i, obj[i].copy()) for i in obj.frame_indexes()],
        "obj_has": [obj.has(i) for i in range(session.nframes)],
        "pal": [pal[i].copy() for i in range(len(pal))],
        "mode": np.array(session.item_values("mode")),
        "samples": (sample_frames, np.array(samples)),
        "level": np.array(session.read_frames("level"))[:, 0],
        "region": session.region(":gfx"),
        "palettes": session.palettes,
        "shots": [session.screen(i) for i in range(session.nframes)],
    }


class PackedRowsTests(unittest.TestCase):
    def test_rows_slices_and_whole_array_match_the_raw_file(self):
        for delta in (True, False, None):
            with tempfile.TemporaryDirectory() as temp_dir, patch.object(session_pack, "CHUNK_BYTES", 5 * 32):
                raw = Path(temp_dir) / "rows.bin"
                data = frames_like_video(23, 32)
                data.tofile(raw)
                write_rows(raw, raw.with_suffix(".sgz"), 32, delta)
                packed = PackedRows(raw.with_suffix(".sgz"))
                self.assertEqual(packed.shape, (23, 32))
                np.testing.assert_array_equal(np.asarray(packed), data)
                for index in (0, 4, 5, 22, -1, np.int64(7)):          # chunk boundaries every 5 rows
                    np.testing.assert_array_equal(packed[index], data[index])
                view = packed[3:12]
                self.assertEqual(len(view), 9)
                np.testing.assert_array_equal(view[6], data[9])
                np.testing.assert_array_equal(packed[:, 0], data[:, 0])
                np.testing.assert_array_equal(packed[::4], data[::4])
                np.testing.assert_array_equal(np.stack(list(packed)), data)
                with self.assertRaises(IndexError):
                    packed[23]
                self.assertFalse(packed[0].flags.writeable)

    def test_empty_file(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            raw = Path(temp_dir) / "rows.bin"
            raw.write_bytes(b"")
            write_rows(raw, raw.with_suffix(".sgz"), 16)
            self.assertEqual(np.asarray(PackedRows(raw.with_suffix(".sgz"))).shape, (0, 16))


class PackSessionTests(unittest.TestCase):
    def test_packed_session_reads_exactly_like_the_raw_one(self):
        with tempfile.TemporaryDirectory() as temp_dir, patch.object(session_pack, "MIN_PACK_BYTES", 0):
            path = Path(temp_dir) / "test_capture"
            write_session(path)
            before = snapshot(Session.load(path))
            loose = np.fromfile(path / "shots" / "15.argb", dtype="<u4").reshape(4, 6)

            saved, now = pack_session(path, log=lambda *_: None)

            self.assertTrue(session_is_packed(path))
            self.assertGreater(saved, 0)
            after_session = Session.load(path)
            self.assertIsInstance(after_session.share_frames(":obj"), SparseShareFrames)
            self.assertIsInstance(after_session.item_frames("pal"), DedupedFrames)
            after = snapshot(after_session)
            for key, value in before.items():
                with self.subTest(key=key):
                    np.testing.assert_equal(after[key], value)
            files = {p.relative_to(path).as_posix() for p in path.rglob("*") if p.is_file()}
            self.assertNotIn("share_vram.bin", files)
            self.assertIn("share_vram.sgz", files)
            self.assertIn("palettes.sgz", files)
            self.assertIn("regions/gfx.zlib", files)
            self.assertIn("shots/10.png", files)
            self.assertFalse(any(name.endswith(".argb") for name in files))
            np.testing.assert_array_equal(session_pack.png_to_argb(path / "shots" / "15.png"), loose)
            # per-frame values stay raw: the app reads read_level.bin directly
            self.assertIn("read_level.bin", files)
            self.assertIn("item_mode.bin", files)
            self.assertFalse(any(name.endswith(".tmp") for name in files))

            # packing again changes nothing
            self.assertEqual(pack_session(path, log=lambda *_: None), (0, 0))
            np.testing.assert_equal(snapshot(Session.load(path))["vram"], before["vram"])

    def test_small_files_stay_raw(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "test_capture"
            write_session(path)
            pack_session(path, log=lambda *_: None)
            self.assertTrue((path / "share_vram.bin").is_file())       # under MIN_PACK_BYTES
            self.assertTrue((path / "shots" / "10.png").is_file())     # screenshots and regions always packed
            self.assertTrue(session_is_packed(path))


if __name__ == "__main__":
    unittest.main()
