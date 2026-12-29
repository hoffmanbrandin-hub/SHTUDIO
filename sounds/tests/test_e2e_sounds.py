"""Audit checks: damaged .wav files never stop a scan (the wave module raises odd errors on them), 8/16/24/32-bit
mono + many-channel files outline the same, a damaged library file still opens, left-over downloads are cleared."""
import random
import struct
import sys
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sounds  # noqa: E402


def _wav(path, ch, width, sr=8000, n=8000):
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = bytearray()
    for i in range(n):
        v = (0.9 if i < n // 2 else 0.2) * (1 if (i // 10) % 2 else -1)
        for _ in range(ch):
            frames += bytes([int(128 + v * 127)]) if width == 1 else int(v * (2 ** (8 * width - 1) - 1)).to_bytes(width, "little", signed=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(width)
        w.setframerate(sr)
        w.writeframes(bytes(frames))
    return path


def test_every_sample_width_gives_the_same_outline(tmp_path):
    for ch in (1, 2, 6):
        for width in (1, 2, 3, 4):
            pk = sounds.peaks(_wav(tmp_path / f"t{ch}{width}.wav", ch, width))
            assert len(pk) == 25 and min(pk[:12]) > 0.95 and max(pk[13:]) < 0.3, (ch, width, pk)


def test_damaged_wavs_never_raise_and_never_stop_a_scan(tmp_path):
    good = _wav(tmp_path / "src.wav", 2, 3).read_bytes()
    rnd = random.Random(3)
    lib = sounds.Library(tmp_path / "lib")
    for i in range(300):
        b = bytearray(good)
        if i % 3 == 0:
            b[rnd.randrange(0, 60)] = rnd.randrange(256)
        elif i % 3 == 1:
            b = b[:rnd.randrange(0, len(b))]
        else:
            pos = rnd.randrange(0, 60)
            b[pos:pos + 4] = struct.pack("<I", rnd.choice([0, 1, 0xFFFFFFFF, 2 ** 31]))
        f = tmp_path / "bad.wav"
        f.write_bytes(bytes(b))
        sounds._wav_samples(f, 600)  # (None or samples: never an error)
        if i < 12:
            (lib.root / "Broken" / f"b{i}.wav").parent.mkdir(parents=True, exist_ok=True)
            (lib.root / "Broken" / f"b{i}.wav").write_bytes(bytes(b))
    r = lib.scan()
    assert r["total"] == 12


def test_damaged_library_file_still_opens_and_leftovers_go(tmp_path):
    root = tmp_path / "lib" / sounds.SOUNDS_DIR
    (root / "Freesound").mkdir(parents=True)
    (root / sounds.DB_NAME).write_text('["not", "a", "library"]', encoding="utf-8")
    (root / "Freesound" / "x - 1.123-456.part").write_bytes(b"half")
    (root / "tmpabc.part").write_bytes(b"half")
    lib = sounds.Library(tmp_path / "lib")
    assert lib.db["files"] == {} and lib.search()["count"] == 0
    assert not list(root.rglob("*.part"))
    (root / sounds.DB_NAME).write_text('{"files": [], "tags": "x", "fav": {}}', encoding="utf-8")
    lib = sounds.Library(tmp_path / "lib")
    assert lib.overview()["total"] == 0
    lib.set_tags("k", add=["a"])
    assert lib.db["tags"] == {"k": ["a"]}
