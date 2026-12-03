"""死亡 / 复活检测：只看画面颜色。

英雄联盟死亡时会整屏去色（灰掉），复活瞬间恢复彩色。所以我们不需要 OCR，
只要盯住「画面饱和度相对基线的比例」：
    sat_ratio < dead_ratio   → 判定死亡
    sat_ratio > alive_ratio  → 判定复活

基线由玩家在存活状态下校准（默认自动采样 2 秒）。
阈值、帧数、最短死亡时长都能在 config 里调，避免不同显示器/画质下的误判。
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


@dataclass
class DeathConfig:
    dead_ratio: float = 0.55      # 饱和度 ≤ 基线的 55% 视为死亡
    alive_ratio: float = 0.85     # 回到基线的 85% 视为复活
    confirm_frames: int = 3       # 连续几帧才确认死亡
    alive_frames: int = 4         # 连续几帧才确认复活
    min_dead_seconds: float = 1.5  # 过短的灰屏（切镜头/加载）不算死亡
    center_crop: float = 0.7      # 只看画面中间 70%，避开边框 UI


@dataclass
class DeathState:
    state: str = "alive"          # alive | suspect | dead
    baseline: float = 0.0
    last_ratio: float = 1.0
    dead_since: float = 0.0
    frames: int = 0
    events: list[tuple[str, float]] = field(default_factory=list)


def saturation_ratio(frame: np.ndarray, cfg: DeathConfig) -> float:
    """返回画面饱和度均值（0~255 的 HSV S 通道）。"""
    if frame is None or frame.size == 0:
        return 0.0
    h, w = frame.shape[:2]
    ch = int(h * (1 - cfg.center_crop) / 2)
    cw = int(w * (1 - cfg.center_crop) / 2)
    crop = frame[ch:h - ch, cw:w - cw] if ch or cw else frame
    # 简易 HSV 的 S：max-min / max
    f = crop.astype(np.float32)
    mx = f.max(axis=2)
    mn = f.min(axis=2)
    s = np.where(mx > 1e-3, (mx - mn) / np.maximum(mx, 1e-3), 0.0)
    return float(s.mean() * 255.0)


class DeathDetector:
    def __init__(self, cfg: DeathConfig | None = None):
        self.cfg = cfg or DeathConfig()
        self.st = DeathState()
        self._calib: list[float] = []

    # ---------------------------------------------------------------- 校准
    def calibrate(self, frames: list[np.ndarray]) -> float:
        vals = [saturation_ratio(f, self.cfg) for f in frames if f is not None]
        vals = [v for v in vals if v > 0.5]
        if not vals:
            return 0.0
        vals.sort()
        mid = vals[len(vals) // 2]
        self.st.baseline = mid
        return mid

    def add_calibration_frame(self, frame: np.ndarray) -> float:
        v = saturation_ratio(frame, self.cfg)
        if v > 0.5:
            self._calib.append(v)
        if len(self._calib) >= 10:
            self.st.baseline = float(np.median(self._calib))
            self._calib = []
        return self.st.baseline

    # ---------------------------------------------------------------- 主循环
    def update(self, frame: np.ndarray, now: float) -> str | None:
        """喂一帧，返回事件：'death' / 'respawn' / None。"""
        if self.st.baseline <= 0.5:
            self.add_calibration_frame(frame)
            self.st.last_ratio = saturation_ratio(frame, self.cfg)
            return None
        ratio = saturation_ratio(frame, self.cfg) / self.st.baseline
        self.st.last_ratio = ratio
        cfg = self.cfg

        if self.st.state in ("alive", "suspect"):
            if ratio <= cfg.dead_ratio:
                self.st.frames += 1
                if self.st.frames >= cfg.confirm_frames:
                    self.st.state = "dead"
                    self.st.dead_since = now
                    self.st.frames = 0
                    self.st.events.append(("death", now))
                    return "death"
                self.st.state = "suspect"
            else:
                self.st.frames = 0
                self.st.state = "alive"
            return None

        # dead
        if ratio >= cfg.alive_ratio:
            self.st.frames += 1
            if self.st.frames >= cfg.alive_frames and (now - self.st.dead_since) >= cfg.min_dead_seconds:
                self.st.state = "alive"
                self.st.frames = 0
                self.st.events.append(("respawn", now))
                return "respawn"
        else:
            self.st.frames = 0
        return None

    @property
    def dead_seconds(self) -> float:
        return self.st.dead_since

    def reset(self) -> None:
        self.st = DeathState()
        self._calib = []
