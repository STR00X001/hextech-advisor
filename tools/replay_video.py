"""用录像跑检测器，生成一份「状态时间轴」报告，作为回归测试素材。

    python tools/replay_video.py 录像.mp4 --fps 2 --out /tmp/report.json

输出：各状态的段数与起止时间（游戏/三选一/计分板/死亡），以及每段中点的时间戳，
方便和人工观察对照。需要系统里有 ffmpeg。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from advisor.vision import screens  # noqa: E402


def extract(video: Path, fps: int, out: Path) -> int:
    out.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-vf",
                    f"fps={fps},scale=480:-1", str(out / "f_%05d.jpg")], check=True)
    return len(list(out.glob("f_*.jpg")))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--fps", type=int, default=2)
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    with tempfile.TemporaryDirectory() as td:
        n = extract(Path(args.video), args.fps, Path(td))
        kinds = []
        for f in sorted(Path(td).glob("f_*.jpg")):
            kinds.append(screens.classify(np.asarray(Image.open(f).convert("RGB"))).kind)
    segs = {}
    for k in ("game", "cards", "scoreboard", "dead", "loading"):
        out = []
        start = None
        for i, v in enumerate(kinds):
            if v == k and start is None:
                start = i
            if v != k and start is not None:
                out.append((start / args.fps, i / args.fps))
                start = None
        if start is not None:
            out.append((start / args.fps, len(kinds) / args.fps))
        out = [(round(a, 1), round(b, 1)) for a, b in out if b - a >= 0.5]
        segs[k] = {"count": len(out), "seconds": round(sum(b - a for a, b in out), 1), "segments": out}
    report = {"video": args.video, "fps": args.fps, "frames": n, "states": segs}
    text = json.dumps(report, ensure_ascii=False, indent=1)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
