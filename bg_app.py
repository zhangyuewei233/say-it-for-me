#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SayItForMe
==========================

按住 Alt 说话 → 松开自动识别(MiniMax ASR) → 合成语音(MiniMax T2A) → 叮一声
按 V 播放到指定输出设备（例如 VB-CABLE，让游戏把它当麦克风）
按 Esc 丢弃当前结果

托盘常驻、无主窗口；设置页可选麦克风 / 输出设备 / 音色 / 热键。

依赖：numpy, sounddevice, pystray, Pillow（tkinter 为 Python 自带）
"""

from __future__ import annotations

import ctypes
import io
import json
import math
import os
import queue
import sys
import tempfile
import threading
import time
import uuid
import wave
import zipfile
from dataclasses import asdict, dataclass, fields, replace
from datetime import datetime
from pathlib import Path
from typing import Optional
from urllib import error as urlerror
from urllib import request as urlrequest

import numpy as np

try:
    import sounddevice as sd
except Exception as _exc:  # pragma: no cover - 无音频设备/未安装
    sd = None
    _SD_ERR = str(_exc)
else:
    _SD_ERR = ""

try:
    import pystray
    from PIL import Image
except Exception as _exc:  # pragma: no cover
    pystray = None
    Image = None
    _TRAY_ERR = str(_exc)
else:
    _TRAY_ERR = ""

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from app_info import APP_NAME, VERSION

# ---------------------------------------------------------------- 主题
BG = "#0e1014"
SURFACE = "#161a21"
SURFACE2 = "#1e232c"
BORDER = "#2a3039"
TEXT = "#e6e9ef"
MUTED = "#8b94a3"
ACCENT = "#ff6b3d"
GREEN = "#3ddc84"
RED = "#ff5c5c"
YELLOW = "#ffc857"
FONT = "Microsoft YaHei UI"

APPDATA_DIR = Path(os.environ.get("APPDATA") or Path.home())
CONFIG_DIR = APPDATA_DIR / APP_NAME
CONFIG_PATH = CONFIG_DIR / "config.json"
LEGACY_CONFIG_PATH = APPDATA_DIR / "MiniMaxVoice" / "config.json"
LOG_PATH = CONFIG_DIR / "log.txt"
ICON_PATH = Path(__file__).resolve().parent / "assets" / "icon.ico"
LOG_LIMIT = 512 * 1024
_LOG_LOCK = threading.Lock()

BASE_PRESETS = {
    "https://api.minimax.cn": "国内站 api.minimax.cn",
    "https://api.minimax.io": "海外站 api.minimax.io",
}

MODELS = [
    ("speech-2.8-turbo", "speech-2.8-turbo — 低延迟（推荐）"),
    ("speech-2.8-hd", "speech-2.8-hd — 最佳音质"),
    ("speech-2.6-turbo", "speech-2.6-turbo — 旧版涡轮"),
    ("speech-2.6-hd", "speech-2.6-hd — 旧版 HD（legacy）"),
]

VOICES = [
    ("female-shaonv", "female-shaonv · 少女音 · 中文"),
    ("male-qn-qingse", "male-qn-qingse · 青涩青年音色"),
    ("female-yujie", "female-yujie · 御姐音色"),
    ("male-qn-jingying", "male-qn-jingying · 精英青年音色"),
    ("female-chengshu", "female-chengshu · 成熟女性音色"),
    ("female-tianmei", "female-tianmei · 甜美女性音色"),
    ("presenter_male", "presenter_male · 男性主持人"),
    ("presenter_female", "presenter_female · 女性主持人"),
    ("audiobook_male_1", "audiobook_male_1 · 男性有声书1"),
    ("audiobook_female_1", "audiobook_female_1 · 女性有声书1"),
    ("Chinese (Mandarin)_Lyrical_Voice", "Chinese (Mandarin)_Lyrical_Voice · 抒情"),
    ("Cantonese_GentleLady", "粤语 · 温柔女声"),
    ("Cantonese_PlayfulMan", "粤语 · 俏皮男声"),
    ("English_Graceful_Lady", "English_Graceful_Lady · 优雅英文女声"),
]

EMOTIONS = [
    ("", "自动（跟随文本）"),
    ("happy", "开心 happy"),
    ("sad", "悲伤 sad"),
    ("angry", "生气 angry"),
    ("fearful", "害怕 fearful"),
    ("calm", "平静 calm"),
    ("surprised", "惊讶 surprised"),
    ("fluent", "流畅 fluent（仅 2.6）"),
    ("whisper", "耳语 whisper（仅 2.6）"),
]

VK_NAMES = {
    0x12: "Alt", 0xA4: "左 Alt", 0xA5: "右 Alt", 0x56: "V", 0x1B: "Esc",
    0x11: "Ctrl", 0x10: "Shift", 0x20: "空格", 0x14: "CapsLock", 0x09: "Tab",
    0x70: "F1", 0x71: "F2", 0x72: "F3", 0x73: "F4", 0x74: "F5", 0x75: "F6",
    0x76: "F7", 0x77: "F8", 0x78: "F9", 0x79: "F10", 0x7A: "F11", 0x7B: "F12",
    0xC0: "`", 0x51: "Q", 0x45: "E", 0x52: "R", 0x54: "T", 0x59: "Y", 0x55: "U",
    0x49: "I", 0x4F: "O", 0x50: "P", 0x41: "A", 0x53: "S", 0x44: "D", 0x46: "F",
    0x47: "G", 0x48: "H", 0x4A: "J", 0x4B: "K", 0x4C: "L", 0x5A: "Z", 0x58: "X",
    0x43: "C", 0x42: "B", 0x4E: "N", 0x4D: "M", 0xBE: ".",
}

# ---------------------------------------------------------------- 工具


def log(msg: str) -> None:
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg[:2048]}\n".encode("utf-8", "replace")
    try:
        with _LOG_LOCK:
            LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
            size = LOG_PATH.stat().st_size if LOG_PATH.exists() else 0
            if size + len(line) > LOG_LIMIT:
                backup = LOG_PATH.with_suffix(".1.txt")
                if size > LOG_LIMIT:
                    with LOG_PATH.open("rb") as file:
                        file.seek(-LOG_LIMIT, os.SEEK_END)
                        backup.write_bytes(file.read().partition(b"\n")[2])
                    LOG_PATH.write_bytes(line)
                    return
                LOG_PATH.replace(backup)
            with LOG_PATH.open("ab") as file:
                file.write(line)
    except Exception:
        pass


def vk_name(code: int) -> str:
    return VK_NAMES.get(code, f"VK_{code:02X}")


def enable_dpi_awareness() -> None:
    if os.name != "nt":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


@dataclass
class Config:
    api_key: str = ""
    deepseek_api_key: str = ""
    smart_enabled: bool = False
    base_url: str = "https://api.minimax.cn"
    tts_model: str = "speech-2.8-turbo"
    voice_id: str = "female-shaonv"
    emotion: str = ""
    speed: float = 1.0
    tts_sample_rate: int = 44100
    asr_model: str = "asr-1.0"
    asr_language: str = "zh"
    input_device: str = ""
    output_device: Optional[str] = None  # None 自动选择，空字符串使用系统默认设备
    monitor_local: bool = False
    ding_enabled: bool = True
    ding_volume: float = 0.5
    hotkey_talk: int = 0x12
    hotkey_play: int = 0x56
    hotkey_cancel: int = 0x1B
    min_speech_ms: int = 350
    first_run: bool = True

    @classmethod
    def load(cls) -> "Config":
        cfg = cls()
        try:
            path = CONFIG_PATH if CONFIG_PATH.exists() else LEGACY_CONFIG_PATH
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
        except Exception:
            return cfg
        if not isinstance(raw, dict):
            return cfg
        valid = {f.name for f in fields(cls)}
        for key, value in raw.items():
            if key in valid:
                if key in ("input_device", "output_device") and isinstance(value, str):
                    while value.endswith("（未找到）"):
                        value = value.removesuffix("（未找到）")
                setattr(cfg, key, value)
        return cfg

    def save(self) -> None:
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=CONFIG_PATH.parent,
                                         prefix="config-", suffix=".tmp", delete=False) as file:
            temporary_path = Path(file.name)
            try:
                json.dump(asdict(self), file, ensure_ascii=False, indent=2)
                file.close()
                temporary_path.replace(CONFIG_PATH)
            finally:
                file.close()
                temporary_path.unlink(missing_ok=True)

    def resolve_key(self) -> str:
        return (self.api_key or os.environ.get("MINIMAX_API_KEY", "")).strip()

    def resolve_deepseek_key(self) -> str:
        return self.deepseek_api_key.strip() or os.environ.get("DEEPSEEK_API_KEY", "").strip()

    @property
    def uses_cantonese(self) -> bool:
        return self.voice_id.startswith("Cantonese_")

    def hotkeys(self) -> list[int]:
        return [self.hotkey_talk, self.hotkey_play, self.hotkey_cancel]


# ---------------------------------------------------------------- 音频设备

DEFAULT_DEVICE_LABEL = "（系统默认）"
AUTO_OUTPUT_LABEL = "（自动选择，优先 VB-CABLE）"


def is_cable_input(name: str) -> bool:
    return "cable input" in name.casefold()


def _devices(kind: str) -> list[dict]:
    if sd is None:
        return []
    try:
        devices = sd.query_devices()
        hostapis = sd.query_hostapis() if kind == "output" and devices else ()
        items = {}
        for idx, dev in enumerate(devices):
            ch = dev["max_input_channels"] if kind == "input" else dev["max_output_channels"]
            if ch > 0:
                name = dev["name"]
                key = name.casefold()
                api = hostapis[dev["hostapi"]]["name"] if hostapis else ""
                preferred = is_cable_input(name) and "wasapi" in api.casefold()
                item = {"index": idx, "name": name, "rate": int(dev["default_samplerate"]),
                        "channels": ch, "preferred": preferred}
                if key not in items or (preferred and not items[key]["preferred"]):
                    items[key] = item
        return sorted(items.values(), key=lambda item: not item["preferred"])
    except Exception as exc:
        log(f"枚举音频设备失败: {exc}")
        return []


def list_input_devices() -> list[dict]:
    return _devices("input")


def list_output_devices() -> list[dict]:
    return _devices("output")


def find_device(name: str, kind: str) -> Optional[int]:
    """空名称使用系统默认，指定设备缺失时报告错误。"""
    if not name:
        return None
    wanted = name.casefold()
    devices = _devices(kind)
    for dev in devices:
        if dev["name"].casefold() == wanted:
            if kind == "output" and is_cable_input(name) and not dev["preferred"] and len(name) == 31:
                # MME may expose only the first 31 characters of a Windows endpoint name.
                matches = [item for item in devices if item["preferred"] and item["name"].casefold().startswith(wanted)]
                if len(matches) == 1:
                    return matches[0]["index"]
            return dev["index"]
    label = "麦克风" if kind == "input" else "输出设备"
    raise RuntimeError(f"找不到{label}「{name}」，请重新连接或在设置中选择设备")


def cable_input(devices: list[dict]) -> str:
    return next((dev["name"] for dev in devices if is_cable_input(dev["name"])), "")


def resolve_output(name: Optional[str]) -> str:
    return cable_input(list_output_devices()) if name is None else name


def system_output_is_cable() -> bool:
    return sd is not None and is_cable_input(sd.query_devices(kind="output")["name"])


def run_as_admin(exe_path: str) -> None:
    """用 ShellExecuteW 以管理员权限启动安装程序（会弹 UAC）。"""
    try:
        ret = int(ctypes.windll.shell32.ShellExecuteW(None, "runas", exe_path, None, None, 1))
    except Exception as exc:
        raise OSError(f"无法调用系统提权接口：{exc}")
    if ret == 1223:
        raise OSError("你在 UAC 弹窗里点了「否」，安装没开始")
    if ret == 5:
        raise OSError("权限被拒绝（UAC 被策略拦截？）")
    if ret <= 32:
        raise OSError(f"启动安装程序失败，ShellExecuteW 返回 {ret}")


def cable_setup(archive: zipfile.ZipFile, folder: Path) -> Path:
    names = archive.namelist()
    for name in ("VBCABLE_Setup_x64.exe", "VBCABLE_Setup.exe"):
        if name in names:
            archive.extractall(folder)
            return folder / name
    raise RuntimeError("压缩包里没找到 VB-CABLE 安装程序")


def resample(x: np.ndarray, src: int, dst: int) -> np.ndarray:
    if src == dst or x.size == 0:
        return x.astype(np.float32, copy=False)
    n = max(1, int(round(x.size * dst / src)))
    xp = np.linspace(0.0, 1.0, x.size, endpoint=False)
    xq = np.linspace(0.0, 1.0, n, endpoint=False)
    return np.interp(xq, xp, x).astype(np.float32)


def float_to_pcm16(x: np.ndarray) -> np.ndarray:
    return np.clip(x * 32767.0, -32768, 32767).astype(np.int16)


def pcm16_to_wav_bytes(pcm: np.ndarray, rate: int, channels: int = 1) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(np.ascontiguousarray(pcm).tobytes())
    return buf.getvalue()


def encode_asr_audio(samples: np.ndarray, rate: int) -> bytes:
    return pcm16_to_wav_bytes(float_to_pcm16(resample(samples, rate, 16000)), 16000)


def make_ding(volume: float = 0.5) -> np.ndarray:
    """两声清脆的提示音（立体声无效，单声道 float32）。"""
    sr = 44100
    total = int(0.34 * sr)
    out = np.zeros(total, dtype=np.float32)
    for start, freq in ((0.0, 1046.5), (0.13, 1568.0)):
        length = int(0.16 * sr)
        t = np.arange(length) / sr
        env = np.minimum(1.0, t / 0.005) * np.exp(-t * 18.0)
        tone = np.sin(2 * np.pi * freq * t) * env * 0.6
        s = int(start * sr)
        out[s:s + length] += tone[: total - s]
    return np.clip(out * volume, -1.0, 1.0)


def make_beep(freq: float = 880.0, duration: float = 0.09, volume: float = 0.55) -> np.ndarray:
    """单音提示音：两端带淡入淡出，避免爆音，用于“开始/结束录音”的即时反馈。"""
    sr = 44100
    total = max(int(duration * sr), 64)
    t = np.arange(total) / sr
    attack = np.minimum(1.0, t / 0.004)
    release = np.clip((duration - t) / 0.02, 0.0, 1.0)
    env = attack * release
    tone = np.sin(2 * np.pi * freq * t) * env * volume
    return np.clip(tone.astype(np.float32), -1.0, 1.0)


class Recorder:
    def __init__(self):
        self._stream = None
        self._chunks: list[np.ndarray] = []
        self.rate = 48000
        self._lock = threading.Lock()

    def _callback(self, indata, frames, time_info, status):
        with self._lock:
            self._chunks.append(indata[:, 0].copy())

    def start(self, device_name: str) -> int:
        if sd is None:
            raise RuntimeError(f"音频库不可用: {_SD_ERR}")
        idx = find_device(device_name, "input")
        dev = sd.query_devices(idx) if idx is not None else sd.query_devices(kind="input")
        rate = int(dev["default_samplerate"]) if dev else 48000
        self.rate = rate
        with self._lock:
            self._chunks = []
        stream = sd.InputStream(device=idx, channels=1, samplerate=rate,
                                dtype="float32", callback=self._callback)
        try:
            stream.start()
        except Exception:
            stream.close()
            raise
        self._stream = stream
        return rate

    def stop(self) -> tuple[np.ndarray, int]:
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                try:
                    stream.stop()
                finally:
                    stream.close()
            except Exception as exc:
                log(f"关闭录音流失败: {exc}")
        with self._lock:
            chunks, self._chunks = self._chunks, []
        if not chunks:
            return np.zeros(0, dtype=np.float32), self.rate
        return np.concatenate(chunks), self.rate

    def abort(self) -> None:
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                try:
                    stream.abort()
                finally:
                    stream.close()
            except Exception:
                pass
        with self._lock:
            self._chunks = []


class FakeRecorder:
    """没有音频设备时用于联调：每次返回 1.4 秒正弦波。"""

    def __init__(self):
        self.rate = 48000

    def start(self, _device: str) -> int:
        return self.rate

    def stop(self) -> tuple[np.ndarray, int]:
        t = np.arange(int(1.4 * self.rate)) / self.rate
        return (0.25 * np.sin(2 * np.pi * 220 * t)).astype(np.float32), self.rate

    def abort(self) -> None:
        pass


class Player:
    """把 float32 音频送到指定输出设备；支持中途停止。"""

    def __init__(self):
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._lock = threading.Lock()

    def play(self, samples: np.ndarray, rate: int, device_name: str,
             on_finish=None, volume: float = 1.0) -> None:
        self.stop()
        if os.environ.get("MINIMAX_NO_AUDIO"):
            if on_finish:
                on_finish("")
            return
        if sd is None:
            raise RuntimeError(f"音频库不可用: {_SD_ERR}")
        idx = find_device(device_name, "output")
        with self._lock:
            self._stop.set()
            self._stop = stop = threading.Event()
            self._thread = threading.Thread(target=self._run,
                                            args=(samples, rate, idx, volume, stop, on_finish),
                                            daemon=True)
            self._thread.start()

    def _run(self, samples: np.ndarray, rate: int, idx: Optional[int], volume: float,
             stop: threading.Event, on_finish) -> None:
        error = ""
        try:
            dev = sd.query_devices(idx) if idx is not None else sd.query_devices(kind="output")
            target_rate = int(dev["default_samplerate"]) if dev else rate
            max_ch = int(dev["max_output_channels"]) if dev else 1
            channels = 2 if max_ch >= 2 else 1
            data = resample(samples, rate, target_rate) * max(0.0, min(1.5, volume))
            # 很多声卡（含 VB-CABLE）只接受立体声，单声道写进去会直接打不开流
            if stop.is_set():
                return
            stream = sd.OutputStream(device=idx, channels=channels, samplerate=target_rate,
                                     dtype="float32")
            try:
                if stop.is_set():
                    return
                stream.start()
                step = 1024
                for pos in range(0, data.size, step):
                    if stop.is_set():
                        break
                    block = data[pos:pos + step]
                    stream.write(np.repeat(block[:, None], channels, axis=1) if channels > 1 else block)
                if stop.is_set():
                    stream.abort()
                else:
                    stream.stop()
            finally:
                stream.close()
        except Exception as exc:
            log(f"播放失败: {exc}")
            error = str(exc)
        finally:
            with self._lock:
                is_current = self._stop is stop and not stop.is_set()
            if is_current and on_finish is not None and not stop.is_set():
                try:
                    on_finish(error)
                except Exception as exc:
                    log(f"播放回调异常: {exc}")

    def stop(self) -> None:
        with self._lock:
            self._stop.set()
            thread, self._thread = self._thread, None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.0)


# ---------------------------------------------------------------- MiniMax API

class ApiError(Exception):
    def __init__(self, message: str, code: int = -1):
        super().__init__(message)
        self.code = code


def _post(url: str, key: str, body: bytes, content_type: str, timeout: float,
          *, headers: Optional[dict[str, str]] = None) -> dict:
    req = urlrequest.Request(url, data=body, method="POST", headers={
        "Authorization": f"Bearer {key}",
        "Content-Type": content_type,
        **(headers or {}),
    })
    try:
        with urlrequest.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
    except urlerror.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace")[:300]
        except Exception:
            pass
        raise ApiError(f"HTTP {exc.code}: {detail or exc.reason}", exc.code) from None
    except urlerror.URLError as exc:
        raise ApiError(f"网络错误: {exc.reason}（检查网络或代理）") from None
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            return data
    except ValueError:
        pass
    raise ApiError(f"无法解析响应: {raw[:200]!r}")


def _post_multipart(url: str, key: str, fields: dict, file_field: tuple, timeout: float = 40.0,
                    *, headers: Optional[dict[str, str]] = None) -> dict:
    boundary = f"----{APP_NAME}" + uuid.uuid4().hex
    body = io.BytesIO()
    for name, value in fields.items():
        body.write(f"--{boundary}\r\n".encode())
        body.write(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode())
        body.write(str(value).encode("utf-8"))
        body.write(b"\r\n")
    name, filename, content_type, data = file_field
    body.write(f"--{boundary}\r\n".encode())
    body.write(f'Content-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'.encode())
    body.write(f"Content-Type: {content_type}\r\n\r\n".encode())
    body.write(data)
    body.write(b"\r\n")
    body.write(f"--{boundary}--\r\n".encode())
    return _post(url, key, body.getvalue(), f"multipart/form-data; boundary={boundary}", timeout, headers=headers)


TTS_ERR = {
    1000: "未知错误，请稍后重试", 1001: "请求超时", 1002: "触发限流(RPM/并发)，请稍后重试",
    1004: "API Key 无效、未激活或已过期", 1008: "账户余额不足",
    1039: "触发限流(TPM)，请降低频率", 1042: "文本含非法字符超过 10%",
    2013: "参数异常，请检查音色/模型/采样率",
}


def minimax_tts(cfg: Config, text: str, timeout: float = 40.0) -> bytes:
    key = cfg.resolve_key()
    if not key:
        raise ApiError("未配置 API Key：设置里填写，或设环境变量 MINIMAX_API_KEY", 1004)
    payload = {
        "model": cfg.tts_model,
        "text": text,
        "stream": False,
        "voice_setting": {
            "voice_id": cfg.voice_id,
            "speed": float(cfg.speed),
            "vol": 1.0,
            "pitch": 0,
        },
        "audio_setting": {
            "sample_rate": int(cfg.tts_sample_rate),
            "bitrate": 128000,
            "format": "wav",
            "channel": 1,
        },
        "output_format": "hex",
    }
    if cfg.emotion:
        payload["voice_setting"]["emotion"] = cfg.emotion
    if cfg.uses_cantonese:
        payload["language_boost"] = "Chinese,Yue"
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    data = _post(f"{cfg.base_url.rstrip('/')}/v1/t2a_v2", key, body, "application/json", timeout)
    base = data.get("base_resp") or {}
    code = int(base.get("status_code", 0))
    if code != 0:
        raise ApiError(f"[{code}] {TTS_ERR.get(code, base.get('status_msg', ''))}", code)
    audio_hex = (data.get("data") or {}).get("audio")
    if not audio_hex:
        raise ApiError("接口返回空音频（文本可能为空或含不支持的字符）")
    return bytes.fromhex(audio_hex)


def minimax_stt(cfg: Config, wav_bytes: bytes, timeout: float = 40.0) -> str:
    key = cfg.resolve_key()
    if not key:
        raise ApiError("未配置 API Key", 1004)
    fields = {"model": cfg.asr_model, "response_format": "json"}
    headers = None
    if cfg.uses_cantonese:
        headers = {"language": "yue"}
    elif cfg.asr_language:
        fields["language"] = cfg.asr_language
    data = _post_multipart(f"{cfg.base_url.rstrip('/')}/v1/speech_to_text", key,
                           fields, ("file", "audio.wav", "audio/wav", wav_bytes), timeout, headers=headers)
    base = data.get("base_resp") or {}
    code = int(base.get("status_code", 0))
    if code != 0:
        raise ApiError(f"[{code}] {base.get('status_msg', '语音识别失败')}", code)
    text = (data.get("text") or "").strip()
    if not text and data.get("segments"):
        text = "".join(seg.get("text", "") for seg in data["segments"]).strip()
    return text


def deepseek_generate(cfg: Config, instruction: str) -> str:
    key = cfg.resolve_deepseek_key()
    if not key:
        raise ApiError("请在设置中填写 DeepSeek API Key，或设置 DEEPSEEK_API_KEY")
    language = "用繁體字寫自然口語粵語，例如使用『我哋』『唔使急』。" if cfg.uses_cantonese else "默认沿用指令的语言。"
    body = json.dumps({
        "model": "deepseek-flash",
        "thinking": {"type": "disabled"},
        "max_tokens": 96,
        "messages": [
            {"role": "system", "content": "根据玩家的指令，生成能直接通过游戏语音对队友说的一到两句简短口语。"
                                          "只输出要说的话，省略引号、标题和解释。"
                                          f"{language}"
                                          "除非指令已经提供信息，否则不编造队伍、战况或地图细节。"},
            {"role": "user", "content": instruction},
        ],
    }, ensure_ascii=False).encode("utf-8")
    try:
        data = _post("https://api.deepseek.com/chat/completions", key, body, "application/json", 10.0)
    except (ApiError, TimeoutError) as exc:
        code = exc.code if isinstance(exc, ApiError) else -1
        message = f"DeepSeek 请求失败（HTTP {code}）" if code != -1 else "DeepSeek 请求失败，请检查网络或稍后重试"
        raise ApiError(message, code) from None
    choices = data.get("choices") or []
    if choices and choices[0].get("finish_reason") == "stop":
        reply = (choices[0].get("message") or {}).get("content")
        if isinstance(reply, str) and reply.strip():
            return " ".join(reply.split())
    raise ApiError("DeepSeek 没有返回完整话术，请重试")


# ---------------------------------------------------------------- 全局热键

class HotkeyWatcher(threading.Thread):
    """轮询 GetAsyncKeyState，实现全局热键（不需要钩子、不干扰游戏）。"""

    def __init__(self, on_down, on_up, interval: float = 0.012):
        super().__init__(daemon=True)
        self.on_down = on_down
        self.on_up = on_up
        self.interval = interval
        self._stop_event = threading.Event()
        self.keys: tuple[int, ...] = ()

    def set_keys(self, codes: list[int]) -> None:
        self.keys = tuple(dict.fromkeys(codes))

    def run(self) -> None:
        user32 = ctypes.windll.user32
        previous_keys = self.keys
        held = set()
        while not self._stop_event.is_set():
            keys = self.keys
            # 已按住的旧热键要继续监听，直到收到松开事件。
            for code in dict.fromkeys((*keys, *held)):
                is_down = bool(user32.GetAsyncKeyState(code) & 0x8000)
                if is_down == (code in held):
                    continue
                if is_down:
                    held.add(code)
                    if code not in previous_keys:
                        continue
                else:
                    held.remove(code)
                try:
                    (self.on_down if is_down else self.on_up)(code)
                except Exception as exc:
                    log(f"热键回调异常: {exc}")
            previous_keys = keys
            self._stop_event.wait(self.interval)

    def stop(self) -> None:
        self._stop_event.set()


# ---------------------------------------------------------------- 控制器

class Controller:
    """由后台事件线程更新状态。识别、合成和播放线程只回传结果。"""

    def __init__(self, cfg: Config, on_state, dispatch, mock: bool = False):
        self.cfg = cfg
        self.on_state = on_state
        self.dispatch = dispatch
        self.state = "idle"
        self.note = ""
        self.audio: Optional[tuple[np.ndarray, int]] = None
        self.recorder = Recorder()
        self.player = Player()
        # 单独一个播放器负责“本地监听”，否则第二次 play() 会把送进虚拟声卡的那一路停掉
        self.monitor_player = Player()
        # 单独一个播放器放“开始/结束录音”的即时提示音，避免打断正在播放的合成音频
        self.effect_player = Player()
        self._job: Optional[threading.Event] = None
        self._pending: Optional[tuple[np.ndarray, int, Config, bool]] = None
        self._smart_recording = False
        self._playback: Optional[object] = None
        self._mock = mock

    def set_state(self, state: str, note: str = "") -> None:
        self.state = state
        self.note = note
        self.on_state(state, note)

    def _play_effect(self, samples: np.ndarray) -> bool:
        try:
            if system_output_is_cable():
                return False
            self.effect_player.play(samples, 44100, "")
            return True
        except Exception:
            return False

    # ---- 录音
    def talk_down(self) -> None:
        if self.state == "recording" or (self.state == "working" and self._pending is None):
            return
        smart = self.cfg.smart_enabled
        if self.audio is not None:
            self._stop_playback()
        self._pending = None
        self.audio = None
        if smart and not self._mock and not self.cfg.resolve_deepseek_key():
            self.set_state("idle", note="指令模式需要 DeepSeek API Key，请在设置中填写")
            return
        try:
            self.recorder.start(self.cfg.input_device)
        except Exception as exc:
            log(f"无法开始录音：{exc}")
            self.set_state("idle", note=f"无法开始录音：{exc}")
            return
        if self.cfg.ding_enabled:
            self._play_effect(make_beep(1046.5, 0.07, 0.5))
        self._smart_recording = smart
        self.set_state("recording", "正在听指令…" if smart else "")

    def talk_up(self) -> None:
        if self.state != "recording":
            return
        samples, rate = self.recorder.stop()
        if self.cfg.ding_enabled:
            self._play_effect(make_beep(587.3, 0.11, 0.55))
        duration = samples.size / rate if rate else 0.0
        if duration * 1000 < max(100, self.cfg.min_speech_ms):
            self.set_state("idle", note="说话太短，已忽略")
            return
        peak = float(np.max(np.abs(samples))) if samples.size else 0.0
        if peak < 0.004:
            self.set_state("idle", note="没有检测到声音（检查麦克风）")
            return
        job_input = (samples, rate, self.cfg, self._smart_recording)
        if self._job is not None:
            self._pending = job_input
            self.set_state("working", note="等待上一次请求结束")
            return
        self._start_job(*job_input)

    def _start_job(self, samples: np.ndarray, rate: int, cfg: Config, smart: bool) -> None:
        self._job = job = threading.Event()
        self.set_state("working", note="正在识别…")
        threading.Thread(target=self._process, args=(samples, rate, cfg, smart, job), daemon=True).start()

    def _process(self, samples: np.ndarray, rate: int, cfg: Config, smart: bool, job: threading.Event) -> None:
        audio = None
        error = ""
        stage = "识别"
        started = time.monotonic()
        try:
            if job.is_set():
                return
            if self._mock:
                text = "测试语音识别成功，这是后台模式"
                job.wait(0.3)
            else:
                wav = encode_asr_audio(samples, rate)
                if job.is_set():
                    return
                text = minimax_stt(cfg, wav)
            if job.is_set():
                return
            if not text:
                raise ApiError("没听清（识别结果为空），再说一次？")
            log(f"识别完成，耗时 {time.monotonic() - started:.2f}s")
            if smart:
                stage = "生成话术"
                started = time.monotonic()
                self.dispatch(lambda: self._show_processing(job, "DeepSeek 正在生成话术…"))
                if job.is_set():
                    return
                if self._mock:
                    text = "稳住，我们一起打，下一波有机会！"
                    job.wait(0.3)
                else:
                    text = deepseek_generate(cfg, text)
                if job.is_set():
                    return
                log(f"生成话术完成，耗时 {time.monotonic() - started:.2f}s")
            stage = "合成"
            started = time.monotonic()
            self.dispatch(lambda: self._show_processing(job, "正在合成…"))
            if job.is_set():
                return
            if self._mock:
                sr = 44100
                t = np.arange(int(0.9 * sr)) / sr
                audio = ((0.25 * np.sin(2 * np.pi * 440 * t)).astype(np.float32), sr)
                job.wait(0.3)
            else:
                audio = _decode_wav(minimax_tts(cfg, text))
            if not job.is_set():
                log(f"合成完成，耗时 {time.monotonic() - started:.2f}s")
        except Exception as exc:
            error = str(exc) or type(exc).__name__
            code = f"，错误码 {exc.code}" if isinstance(exc, ApiError) and exc.code != -1 else ""
            log(f"{stage}失败（{type(exc).__name__}{code}），耗时 {time.monotonic() - started:.2f}s")
        finally:
            self.dispatch(lambda: self._finish_job(job, audio, error))

    def _show_processing(self, job: threading.Event, note: str) -> None:
        if job is self._job and not job.is_set():
            self.set_state("working", note=note)

    def _finish_job(self, job: threading.Event, audio: Optional[tuple[np.ndarray, int]], error: str) -> None:
        if job is not self._job:
            return
        self._job = None
        if not job.is_set():
            self.audio = audio
            self.set_state("ready" if audio is not None else "idle", "合成完成" if audio is not None else f"失败：{error}")
            if audio is not None and self.cfg.ding_enabled:
                self._play_effect(make_ding(self.cfg.ding_volume))
        if self._pending is not None:
            pending, self._pending = self._pending, None
            self._start_job(*pending)

    # ---- 播放
    def play_ready(self) -> None:
        if self.state == "playing":
            self._stop_playback()
            self.set_state("ready", note="已停止播放")
            return
        if self.state != "ready" or self.audio is None:
            if self.state == "idle":
                self.set_state("idle")
            return
        samples, rate = self.audio
        self.set_state("playing", note="正在播放 → 输出设备")
        cfg = self.cfg
        output = resolve_output(cfg.output_device)
        self._playback = playback = object()
        try:
            self.player.play(samples, rate, output,
                             on_finish=lambda error: self.dispatch(lambda: self._after_play(playback, error)))
        except Exception as exc:
            self._playback = None
            log(f"播放失败：{exc}")
            self.set_state("ready", note=f"播放失败：{exc}")
            return
        if output and cfg.monitor_local:
            try:
                if not system_output_is_cable():
                    self.monitor_player.play(samples, rate, "", volume=0.9)
            except Exception as exc:
                log(f"本地监听播放失败: {exc}")

    def _after_play(self, playback: object, error: str) -> None:
        if self._playback is playback:
            self._playback = None
            if error:
                self.monitor_player.stop()
                self.set_state("ready", note=f"播放失败：{error}")
                return
            self.set_state("ready", note="播放结束，可以松开播放键")
            cue = make_beep(740, 0.18, 0.55)
            # 留给游戏接收尾音的间隔只加在本地提示音上。
            if not self._play_effect(np.pad(cue, (round(44100 * 0.18), 0))):
                self.set_state("ready", note="播放结束；提示音需要可用的系统默认扬声器或耳机")

    def _stop_playback(self) -> None:
        self._playback = None
        self.player.stop()
        self.monitor_player.stop()

    def cancel(self) -> None:
        if self.state == "idle":
            self.set_state("idle")
            return
        if self.state == "recording":
            self.recorder.abort()
        elif self.state in ("ready", "playing"):
            self._stop_playback()
            self.audio = None
            self.set_state("idle", note="已丢弃")
            return
        if self._job is not None:
            self._job.set()
        self._pending = None
        self.set_state("idle", note="已取消")

    def shutdown(self) -> None:
        if self._job is not None:
            self._job.set()
        self._pending = None
        self.recorder.abort()
        self._stop_playback()
        self.effect_player.stop()


def _decode_wav(data: bytes) -> tuple[np.ndarray, int]:
    with wave.open(io.BytesIO(data), "rb") as wf:
        channels, width, rate = wf.getnchannels(), wf.getsampwidth(), wf.getframerate()
        frames = wf.readframes(wf.getnframes())
    if width == 2:
        pcm = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    elif width == 4:
        pcm = np.frombuffer(frames, dtype=np.int32).astype(np.float32) / 2147483648.0
    elif width == 1:
        pcm = (np.frombuffer(frames, dtype=np.uint8).astype(np.float32) - 128) / 128.0
    else:
        raise ValueError(f"不支持 {width * 8}bit")
    if channels > 1:
        pcm = pcm.reshape(-1, channels).mean(axis=1)
    return pcm, rate


# ---------------------------------------------------------------- 托盘图标


def load_tray_icon():
    try:
        with Image.open(ICON_PATH) as icon:
            return icon.ico.getimage((64, 64)).convert("RGBA")
    except (OSError, ValueError) as exc:
        log(f"加载托盘图标失败: {exc}")
        return Image.new("RGBA", (64, 64), ACCENT)


# ---------------------------------------------------------------- 状态提示（不覆盖游戏画面）

# ---------------------------------------------------------------- 设置窗口

class SettingsWindow:
    def __init__(self, app: "BackgroundApp"):
        self.app = app
        self.cfg = replace(app.cfg)
        self.win = tk.Toplevel(app.root)
        self.win.title(f"{APP_NAME} · 设置")
        self.win.configure(bg=BG)
        self.win.geometry("920x720")
        self.win.minsize(780, 460)
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.win.transient()
        self.win.withdraw()
        self._capture_target: Optional[str] = None
        self._build()
        self.refresh_devices()
        # 先算好尺寸再显示，避免窗口先以默认大小画出、再被自动调整尺寸（会闪一下）
        self._autosize()
        self._center()
        self.win.deiconify()
        self.win.lift()

    # ---------- 基础样式
    def _autosize(self) -> None:
        """按内容自适应窗口大小，屏幕上放不下就加滚动条。"""
        try:
            self.win.update_idletasks()
            sw = self.win.winfo_screenwidth()
            sh = self.win.winfo_screenheight()
            head_h = self.head.winfo_reqheight()
            body_h = self.body.winfo_reqheight()
            body_w = self.body.winfo_reqwidth()
            foot_h = self.foot.winfo_reqheight()
            w = min(max(880, body_w + 70), int(sw * 0.94))
            h = min(body_h + head_h + foot_h + 70, int(sh * 0.94))
            self.win.geometry(f"{w}x{h}")
            need = body_h + head_h + foot_h + 70
            if need > h:
                self.vsb.pack(side="right", fill="y")
            else:
                self.vsb.pack_forget()
        except Exception:
            pass

    def _on_body_configure(self, _event=None) -> None:
        try:
            self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        except Exception:
            pass

    def _on_canvas_configure(self, event) -> None:
        try:
            self.canvas.itemconfigure(self._body_id, width=event.width)
        except Exception:
            pass

    def _on_wheel(self, event) -> None:
        try:
            if self.win.winfo_exists():
                self.canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
        except Exception:
            pass

    def _center(self) -> None:
        self.win.update_idletasks()
        x = (self.win.winfo_screenwidth() - self.win.winfo_width()) // 2
        y = (self.win.winfo_screenheight() - self.win.winfo_height()) // 3
        self.win.geometry(f"+{max(0, x)}+{max(0, y)}")

    def _section(self, parent, title: str) -> tk.Frame:
        wrap = tk.Frame(parent, bg=BG)
        wrap.pack(fill="x")
        tk.Label(wrap, text="● " + title, bg=BG, fg=TEXT, font=(FONT, 10, "bold")).pack(anchor="w", pady=(14, 6))
        card = tk.Frame(wrap, bg=SURFACE, padx=14, pady=12, highlightthickness=1,
                        highlightbackground=BORDER)
        card.pack(fill="x")
        return card

    def _row(self, parent, label: str, widget_builder, hint: str = "") -> tk.Widget:
        row = tk.Frame(parent, bg=SURFACE)
        row.pack(fill="x", pady=4)
        tk.Label(row, text=label, bg=SURFACE, fg=MUTED, font=(FONT, 9), width=10, anchor="w").pack(side="left")
        widget = widget_builder(row)
        widget.pack(side="left", fill="x", expand=True)
        if hint:
            tk.Label(row, text=hint, bg=SURFACE, fg=MUTED, font=(FONT, 8)).pack(side="left", padx=(8, 0))
        return widget

    def _entry(self, parent, textvariable) -> tk.Entry:
        return tk.Entry(parent, textvariable=textvariable, bg=SURFACE2, fg=TEXT,
                        insertbackground=TEXT, relief="flat", font=(FONT, 10),
                        highlightthickness=1, highlightbackground=BORDER, highlightcolor=ACCENT)

    # ---------- 布局
    def _build(self) -> None:
        outer = tk.Frame(self.win, bg=BG, padx=22, pady=8)
        outer.pack(fill="both", expand=True)

        head = tk.Frame(outer, bg=BG)
        head.pack(fill="x")
        self.head = head
        tk.Label(head, text=APP_NAME, bg=BG, fg=TEXT, font=(FONT, 16, "bold")).pack(side="left")
        tk.Label(head, text="按住 Alt 说话 · 松开自动识别合成 · 按 V 播到指定设备", bg=BG, fg=MUTED,
                 font=(FONT, 9)).pack(side="left", padx=(12, 0))
        tk.Label(head, text=f"v{VERSION}", bg=BG, fg=MUTED, font=(FONT, 9)).pack(side="right")

        # 内容区放进可滚动画布：不同 DPI / 小屏都不会把下面的选项挤没
        host = tk.Frame(outer, bg=BG)
        host.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(host, bg=BG, highlightthickness=0, bd=0)
        self.vsb = tk.Scrollbar(host, orient="vertical", command=self.canvas.yview,
                                bg=SURFACE2, troughcolor=BG, activebackground=ACCENT,
                                relief="flat", bd=0, width=10)
        self.canvas.configure(yscrollcommand=self.vsb.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.body = tk.Frame(self.canvas, bg=BG)
        self._body_id = self.canvas.create_window((0, 0), window=self.body, anchor="nw")
        self.body.bind("<Configure>", self._on_body_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.win.bind_all("<MouseWheel>", self._on_wheel, add="+")

        body = self.body
        left = tk.Frame(body, bg=BG)
        left.pack(side="left", fill="both", expand=True, padx=(0, 10))
        right = tk.Frame(body, bg=BG)
        right.pack(side="left", fill="both", expand=True, padx=(10, 0))

        # --- 账号
        card = self._section(left, "账号")
        self.var_key = tk.StringVar(value=self.cfg.api_key)
        self.ent_key = self._row(card, "API Key", lambda p: self._entry(p, self.var_key),
                                 "留空读 MINIMAX_API_KEY")
        self.ent_key.configure(show="•")
        self.var_show = tk.BooleanVar(value=False)
        tk.Checkbutton(card, text="显示", variable=self.var_show, command=self._toggle_key,
                       bg=SURFACE, fg=MUTED, selectcolor=SURFACE2, activebackground=SURFACE,
                       activeforeground=TEXT, font=(FONT, 9), bd=0, highlightthickness=0
                       ).pack(anchor="w", pady=(2, 0))
        self.var_base = tk.StringVar(value=BASE_PRESETS.get(self.cfg.base_url, self.cfg.base_url))
        cb = ttk.Combobox(card, textvariable=self.var_base, values=["国内站 api.minimax.cn",
                                                                   "海外站 api.minimax.io"],
                          state="readonly")
        cb.pack(fill="x", pady=(4, 0))

        card = self._section(left, "录音模式")
        self.var_smart = tk.BooleanVar(value=self.cfg.smart_enabled)
        self.var_deepseek = tk.StringVar(value=self.cfg.deepseek_api_key)
        modes = tk.Frame(card, bg=SURFACE)
        modes.pack(fill="x")
        for label, smart in (("复读", False), ("指令", True)):
            tk.Radiobutton(modes, text=label, value=smart, variable=self.var_smart,
                           bg=SURFACE, fg=TEXT, selectcolor=SURFACE2, activebackground=SURFACE,
                           activeforeground=TEXT, font=(FONT, 9), bd=0, highlightthickness=0).pack(side="left", padx=(0, 12))
        key = self._row(card, "DeepSeek Key", lambda p: self._entry(p, self.var_deepseek),
                        "留空读 DEEPSEEK_API_KEY")
        key.configure(show="•")

        # --- 声音
        card = self._section(left, "声音")
        self.var_model = tk.StringVar(value=self._label_for(MODELS, self.cfg.tts_model))
        ttk.Combobox(card, textvariable=self.var_model, values=[label for _, label in MODELS],
                     state="readonly").pack(fill="x")
        self.var_voice = tk.StringVar(value=self._label_for(VOICES, self.cfg.voice_id)
                                      if any(v == self.cfg.voice_id for v, _ in VOICES) else self.cfg.voice_id)
        ttk.Combobox(card, textvariable=self.var_voice, values=[label for _, label in VOICES],
                     state="readonly").pack(fill="x", pady=(6, 0))
        self.var_emotion = tk.StringVar(value=self._label_for(EMOTIONS, self.cfg.emotion))
        ttk.Combobox(card, textvariable=self.var_emotion, values=[label for _, label in EMOTIONS],
                     state="readonly").pack(fill="x", pady=(6, 0))

        # --- 设备
        card = self._section(right, "设备")
        self.var_mic = tk.StringVar(value=self.cfg.input_device or DEFAULT_DEVICE_LABEL)
        self.cb_mic = ttk.Combobox(card, textvariable=self.var_mic, state="readonly")
        self.cb_mic.pack(fill="x")
        tk.Label(card, text="麦克风（识别你说的话）", bg=SURFACE, fg=MUTED, font=(FONT, 8)).pack(anchor="w")
        output = AUTO_OUTPUT_LABEL if self.cfg.output_device is None else self.cfg.output_device
        self.var_out = tk.StringVar(value=output or DEFAULT_DEVICE_LABEL)
        self.cb_out = ttk.Combobox(card, textvariable=self.var_out, state="readonly")
        self.cb_out.pack(fill="x", pady=(8, 0))
        tk.Label(card, text="输出（选 CABLE Input，游戏里麦克风选 CABLE Output）", bg=SURFACE,
                 fg=MUTED, font=(FONT, 8)).pack(anchor="w")
        self.lbl_cable = tk.Label(card, text="", bg=SURFACE, fg=YELLOW, font=(FONT, 8),
                                  justify="left", anchor="w")
        self.lbl_cable.pack(fill="x", pady=(6, 0))
        self.btn_install = tk.Button(card, text="⬇ 一键安装 VB-CABLE 虚拟声卡", command=self.install_cable,
                                     bg=SURFACE2, fg=YELLOW, relief="flat", font=(FONT, 9),
                                     cursor="hand2", padx=10, pady=4, bd=0)
        btn_row = tk.Frame(card, bg=SURFACE)
        btn_row.pack(fill="x", pady=(8, 0))
        self._btn_row = btn_row
        tk.Button(btn_row, text="刷新设备", command=self.refresh_devices, bg=SURFACE2, fg=TEXT,
                  relief="flat", font=(FONT, 9), cursor="hand2", padx=10, pady=3).pack(side="left")
        tk.Button(btn_row, text="测试麦克风", command=self.test_mic, bg=SURFACE2, fg=TEXT,
                  relief="flat", font=(FONT, 9), cursor="hand2", padx=10, pady=3).pack(side="left", padx=6)
        self.btn_test_output = tk.Button(btn_row, text="测试输出", command=self.test_output, bg=SURFACE2, fg=TEXT,
                                         relief="flat", font=(FONT, 9), cursor="hand2", padx=10, pady=3)
        self.btn_test_output.pack(side="left")
        self.output_test_status = tk.Label(card, bg=SURFACE, fg=MUTED, font=(FONT, 8),
                                           anchor="w", justify="left", wraplength=320)
        self.output_test_status.pack(fill="x", pady=(3, 0))
        tk.Button(card, text="📂 从本地安装包", command=self.install_cable_from_file,
                  bg=SURFACE2, fg=MUTED, relief="flat", font=(FONT, 9),
                  cursor="hand2", padx=10, pady=3).pack(anchor="w", pady=(6, 0))

        # --- 热键
        card = self._section(right, "热键")
        self.var_talk = tk.StringVar(value=vk_name(self.cfg.hotkey_talk))
        self.var_play = tk.StringVar(value=vk_name(self.cfg.hotkey_play))
        self.var_cancel = tk.StringVar(value=vk_name(self.cfg.hotkey_cancel))
        self._hotkey_row(card, "说话", self.var_talk, "talk")
        self._hotkey_row(card, "播放", self.var_play, "play")
        self._hotkey_row(card, "丢弃", self.var_cancel, "cancel")
        tk.Label(card, text="按住「说话」录音，松开后合成。合成后按住「播放」，听到结束音再松开。",
                 bg=SURFACE, fg=MUTED, font=(FONT, 8), anchor="w", justify="left",
                 wraplength=320).pack(fill="x", pady=(8, 0))

        # --- 选项
        card = self._section(left, "选项")
        self.var_ding = tk.BooleanVar(value=self.cfg.ding_enabled)
        self.var_monitor = tk.BooleanVar(value=self.cfg.monitor_local)
        for text, var in (("合成完成播放提示音", self.var_ding),
                          ("播放时同时输出到系统扬声器", self.var_monitor)):
            tk.Checkbutton(card, text=text, variable=var, bg=SURFACE, fg=TEXT,
                           selectcolor=SURFACE2, activebackground=SURFACE, activeforeground=TEXT,
                           font=(FONT, 9), bd=0, highlightthickness=0).pack(anchor="w", pady=1)

        # --- 底部
        foot = tk.Frame(outer, bg=BG)
        foot.pack(fill="x", pady=(12, 6))
        self.foot = foot
        tk.Button(foot, text="保存并应用", command=self.save, bg=ACCENT, fg="#1a0d07",
                  activebackground="#ff855f", activeforeground="#1a0d07", relief="flat",
                  font=(FONT, 10, "bold"), padx=18, pady=7, cursor="hand2", bd=0).pack(side="right")
        tk.Button(foot, text="关闭", command=self.close, bg=SURFACE2, fg=TEXT, relief="flat",
                  font=(FONT, 10), padx=14, pady=7, cursor="hand2", bd=0).pack(side="right", padx=8)
        self.status = tk.Label(foot, text="", bg=BG, fg=MUTED, font=(FONT, 9))
        self.status.pack(side="left")

        self.win.bind("<Escape>", lambda _e: self.close())

    def _label_for(self, pairs, value: str) -> str:
        for key, label in pairs:
            if key == value:
                return label
        return value

    def _toggle_key(self) -> None:
        """只切换 API Key 这一个输入框，别碰其他下拉框。"""
        entry = getattr(self, "ent_key", None)
        if entry is not None:
            entry.configure(show="" if self.var_show.get() else "•")

    def _hotkey_row(self, parent, label: str, var: tk.StringVar, target: str) -> None:
        row = tk.Frame(parent, bg=SURFACE)
        row.pack(fill="x", pady=3)
        tk.Label(row, text=label, bg=SURFACE, fg=MUTED, font=(FONT, 9), width=6, anchor="w").pack(side="left")
        btn = tk.Button(row, textvariable=var, bg=SURFACE2, fg=TEXT, relief="flat",
                        font=(FONT, 9), padx=8, pady=2, cursor="hand2", bd=0,
                        command=lambda: self._capture(target, var))
        btn.pack(side="left", fill="x", expand=True)

    def _capture(self, target: str, var: tk.StringVar) -> None:
        self._capture_target = target
        var.set("按下任意键…")
        self.win.bind("<KeyPress>", lambda e: self._on_capture_key(e, target, var))

    def _on_capture_key(self, event, target: str, var: tk.StringVar) -> None:
        code = int(getattr(event, "keycode", 0))
        if code in (0, 0x0D, 0x09):
            return
        var.set(vk_name(code))
        setattr(self.cfg, f"hotkey_{target}", code)
        self.win.unbind("<KeyPress>")
        self._capture_target = None
        self.status.configure(text=f"已设置 {target} = {vk_name(code)}（保存后生效）")

    def refresh_devices(self) -> None:
        ins = list_input_devices()
        outs = list_output_devices()
        missing = []
        for combo, devices, presets in (
            (self.cb_mic, ins, [DEFAULT_DEVICE_LABEL]),
            (self.cb_out, outs, [AUTO_OUTPUT_LABEL, DEFAULT_DEVICE_LABEL]),
        ):
            choices = presets + [dev["name"] for dev in devices]
            selected = combo.get()
            if selected.casefold() not in {name.casefold() for name in choices}:
                choices.append(selected)
                missing.append(selected)
            combo["values"] = choices

        cable_in = cable_input(outs)
        if cable_in:
            self.btn_install.pack_forget()
            self.lbl_cable.configure(
                fg=GREEN,
                text=f"✓ 已检测到虚拟声卡：{cable_in}")
        else:
            self.lbl_cable.configure(
                fg=YELLOW,
                text="⚠ 未检测到 VB-CABLE。自动选择此时使用系统默认输出。")
            self.btn_install.pack(fill="x", pady=(6, 0), before=getattr(self, "_btn_row", None))

        status = f"未找到所选设备：{'、'.join(missing)}" if missing else f"输入 {len(ins)} 个 / 输出 {len(outs)} 个"
        self.status.configure(text=status)

    def _ui(self, action) -> None:
        def apply():
            if self.app.settings_win is self:
                action()

        self.app._ui(apply)

    def _set_status(self, message: str) -> None:
        self._ui(lambda: self.status.configure(text=message))

    def install_cable(self) -> None:
        """下载并运行 VB-CABLE 官方安装包（需要管理员权限会弹 UAC）。"""
        urls = ["https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack46.zip",
                "https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack45.zip"]
        self.btn_install.configure(state="disabled", text="正在下载 VB-CABLE…")
        self.status.configure(text="正在下载 VBCABLE_Driver_Pack46.zip（约 1.3MB）…")

        def work():
            last_exc = None
            for url in urls:
                try:
                    req = urlrequest.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                    with urlrequest.urlopen(req, timeout=120) as resp:
                        total = int(resp.headers.get("Content-Length") or 0)
                        buf = bytearray()
                        while True:
                            chunk = resp.read(65536)
                            if not chunk:
                                break
                            buf.extend(chunk)
                            if total:
                                pct = int(len(buf) * 100 / total)
                                self._set_status(f"正在下载虚拟声卡驱动… {pct}%")
                            else:
                                kb = len(buf) // 1024
                                self._set_status(f"正在下载虚拟声卡驱动… {kb} KB")
                    if len(buf) < 200000:
                        raise RuntimeError(f"下载不完整（只有 {len(buf)} 字节）")
                    with zipfile.ZipFile(io.BytesIO(buf)) as archive:
                        exe = cable_setup(archive, Path(tempfile.mkdtemp(prefix="vbcable-")))
                except Exception as exc:
                    last_exc = exc
                    log(f"下载虚拟声卡失败（{url}）：{exc}")
                    continue
                try:
                    run_as_admin(str(exe))
                except OSError as exc:
                    self._set_status(f"启动安装程序失败：{exc}")
                    break
                self._set_status("已开始安装：请在弹窗里点「Install Driver」，装完重启电脑。")
                break
            else:
                self._ui(lambda: self._cable_failed(last_exc))
            self._ui(lambda: self.btn_install.configure(
                state="normal", text="⬇ 一键安装 VB-CABLE 虚拟声卡"))

        threading.Thread(target=work, daemon=True).start()

    def install_cable_from_file(self) -> None:
        """用浏览器手动下载好安装包后，从这里选本地文件安装。"""
        path = filedialog.askopenfilename(
            title="选择 VBCABLE_Driver_Pack46.zip 或 VBCABLE_Setup_x64.exe",
            filetypes=[("VB-CABLE 安装包", "*.zip *.exe"), ("所有文件", "*.*")])
        if not path:
            return
        try:
            src = Path(path)
            exe = src
            if src.suffix.lower() == ".zip":
                with zipfile.ZipFile(src) as archive:
                    exe = cable_setup(archive, Path(tempfile.mkdtemp(prefix="vbcable-")))
            log(f"从本地安装包启动：{exe}")
            run_as_admin(str(exe))
            self.status.configure(text="已启动安装向导：点 Install Driver，装完重启电脑")
        except Exception as exc:
            log(f"启动本地安装包失败：{exc}")
            self.status.configure(text=f"启动安装程序失败：{exc}")

    def _cable_failed(self, exc) -> None:
        log(f"一键安装虚拟声卡失败：{exc}")
        self.status.configure(
            text=f"自动下载失败：{exc}。可点「从本地安装包」手动选，或浏览器打开 https://vb-audio.com/Cable/")

    def test_mic(self) -> None:
        mic = self._current_mic()
        self.status.configure(text="正在录 2 秒，请说话…")
        self.win.update_idletasks()

        def work():
            try:
                rec = Recorder()
                rec.start(mic)
                time.sleep(2.0)
                samples, _ = rec.stop()
                if samples.size == 0:
                    raise RuntimeError("没有录到数据")
                peak = float(np.max(np.abs(samples)))
                db = 20 * math.log10(max(peak, 1e-6))
                self._set_status(f"麦克风电平峰值 {db:.1f} dB（{'正常' if db > -45 else '太小，检查设备/音量'}）")
            except Exception as exc:
                self._set_status(f"麦克风测试失败：{exc}")

        threading.Thread(target=work, daemon=True).start()

    def test_output(self) -> None:
        selected = self._current_out()
        self.btn_test_output.configure(state="disabled")
        self.output_test_status.configure(text="正在打开输出设备…")

        def report(message):
            def update():
                self.output_test_status.configure(text=message)
                self.btn_test_output.configure(state="normal")

            self._ui(update)

        def work():
            if self.app.settings_win is not self:
                return
            out = resolve_output(selected)
            target = out or "系统默认输出"
            if selected is None and not out:
                target = "系统默认输出（未检测到 VB-CABLE）"
            self._ui(lambda: self.output_test_status.configure(text=f"正在向 {target} 播放测试音…"))

            def finished(error):
                if error:
                    report(f"{target} 播放失败：{error}")
                elif is_cable_input(out):
                    report(f"{target} 已播完测试音。请查看 Windows 录音设备的 CABLE Output 电平。")
                else:
                    report(f"{target} 已播完测试音")

            try:
                self.app.test_player.play(make_beep(740, 3.0, 0.35), 44100, out, on_finish=finished)
            except Exception as exc:
                log(f"测试输出失败：{exc}")
                finished(str(exc) or type(exc).__name__)

        self.app._control(work)

    def _current_mic(self) -> str:
        value = self.var_mic.get()
        return "" if value == DEFAULT_DEVICE_LABEL else value

    def _current_out(self) -> Optional[str]:
        value = self.var_out.get()
        if value == AUTO_OUTPUT_LABEL:
            return None
        return "" if value == DEFAULT_DEVICE_LABEL else value

    def save(self) -> None:
        cfg = self.cfg
        cfg.smart_enabled = bool(self.var_smart.get())
        keys = cfg.hotkeys()
        if len(set(keys)) != len(keys):
            self.status.configure(text="热键冲突，请为每个功能使用不同按键")
            return
        cfg.api_key = self.var_key.get().strip()
        cfg.deepseek_api_key = self.var_deepseek.get().strip()
        base_label = self.var_base.get()
        cfg.base_url = "https://api.minimax.io" if "海外" in base_label else "https://api.minimax.cn"
        cfg.tts_model = self._key_for(MODELS, self.var_model.get(), cfg.tts_model)
        cfg.voice_id = self._key_for(VOICES, self.var_voice.get(), cfg.voice_id)
        cfg.emotion = self._key_for(EMOTIONS, self.var_emotion.get(), cfg.emotion)
        cfg.input_device = self._current_mic()
        cfg.output_device = self._current_out()
        cfg.ding_enabled = bool(self.var_ding.get())
        cfg.monitor_local = bool(self.var_monitor.get())
        cfg.first_run = False
        saved = replace(cfg)

        def work():
            try:
                saved.save()
            except Exception as exc:
                error = f"保存失败：{exc}"
                self._ui(lambda: messagebox.showerror(APP_NAME, error, parent=self.win))
                return
            self.app.apply_config(saved)
            self._set_status("已保存并生效 ✓")

        self.app._control(work)

    def _key_for(self, pairs, label: str, fallback: str) -> str:
        for key, text in pairs:
            if text == label:
                return key
        return fallback or label

    def close(self) -> None:
        try:
            self.win.unbind_all("<MouseWheel>")
        except Exception:
            pass
        try:
            self.win.destroy()
        except Exception:
            pass
        self.app.settings_win = None
        self.app._control(self.app.test_player.stop)


# ---------------------------------------------------------------- 主程序

class BackgroundApp:
    def __init__(self, cfg: Config, mock: bool = False):
        if cfg.first_run and cfg.output_device is None and resolve_output(None):
            cfg.monitor_local = True
        self.cfg = cfg
        self.mock = mock
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title(APP_NAME)
        self.root.configure(bg=BG)
        try:
            self.root.iconbitmap(default=str(ICON_PATH))
        except tk.TclError as exc:
            log(f"加载窗口图标失败: {exc}")
        self._style()
        self.events: queue.Queue = queue.Queue()
        self._ui_queue: queue.Queue = queue.Queue()
        self._ui_ready = threading.Event()
        self._tk_thread = threading.current_thread()
        self.controller = Controller(cfg, self._on_state, self._control, mock)
        self.player = Player()
        self.test_player = Player()
        self.settings_win: Optional[SettingsWindow] = None
        self.tray = None
        self.watcher: Optional[HotkeyWatcher] = None
        self._recording_key: Optional[int] = None
        self._quitting = False
        self._pump_enabled = bool(os.environ.get("MINIMAX_CLASSIC_LOOP"))
        self._build_tray()
        if not os.environ.get("MINIMAX_NO_HOTKEYS"):
            self._start_hotkeys()
        threading.Thread(target=self._watch_show_request, daemon=True).start()
        self._worker_thread = threading.Thread(target=self._worker, daemon=True)
        self._worker_thread.start()
        if self._pump_enabled:
            self.root.after(60, self._pump)
        if "--sim-flow" in sys.argv:
            self.root.after(1200, lambda: self._on_key_down(self.cfg.hotkey_talk))
            self.root.after(4600, lambda: self._on_key_up(self.cfg.hotkey_talk))
            self.root.after(7000, lambda: self._on_key_down(self.cfg.hotkey_play))
        self.root.protocol("WM_DELETE_WINDOW", self.quit)

    def _watch_show_request(self) -> None:
        """第二次启动时（被互斥量挡住），通过命名事件唤起设置窗口。"""
        if os.name != "nt":
            return
        try:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            handle = kernel32.CreateEventW(None, False, False, SHOW_EVENT_NAME)
        except Exception:
            return
        if not handle:
            return
        while not self._quitting:
            if kernel32.WaitForSingleObject(handle, 400) == 0:
                self.post("open_settings")
        try:
            kernel32.CloseHandle(handle)
        except Exception:
            pass

    def _style(self) -> None:
        self.root.option_add("*Font", (FONT, 9))
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("TCombobox", fieldbackground=SURFACE2, background=SURFACE2, foreground=TEXT,
                        arrowcolor=TEXT, bordercolor=BORDER, lightcolor=SURFACE2, darkcolor=SURFACE2,
                        padding=(8, 4))
        style.map("TCombobox", fieldbackground=[("readonly", SURFACE2)],
                  foreground=[("readonly", TEXT)], selectbackground=[("readonly", SURFACE2)],
                  selectforeground=[("readonly", TEXT)])
        self.root.option_add("*TCombobox*Listbox.background", SURFACE2)
        self.root.option_add("*TCombobox*Listbox.foreground", TEXT)
        self.root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        self.root.option_add("*TCombobox*Listbox.selectForeground", "#1a0d07")

    # ---------- 托盘
    def _build_tray(self) -> None:
        if os.environ.get("MINIMAX_NO_TRAY") or pystray is None:
            log(f"托盘不可用: {_TRAY_ERR}")
            return
        menu = pystray.Menu(
            pystray.MenuItem("打开设置", lambda: self.post("open_settings"), default=True),
            pystray.MenuItem("录音模式", pystray.Menu(
                pystray.MenuItem("复读", lambda: self._control(lambda: self._switch_mode(False)),
                                 checked=lambda item: not self.cfg.smart_enabled, radio=True),
                pystray.MenuItem("指令", lambda: self._control(lambda: self._switch_mode(True)),
                                 checked=lambda item: self.cfg.smart_enabled, radio=True),
            )),
            pystray.MenuItem("测试提示音", lambda: self.post("test_ding")),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出", lambda: self.post("quit")),
        )
        self.tray = pystray.Icon(APP_NAME, load_tray_icon(), APP_NAME, menu)
        self._render_state("idle", "", 0)
        threading.Thread(target=self.tray.run, daemon=True).start()

    def post(self, event: str, **payload) -> None:
        self.events.put((event, payload))

    def _control(self, action) -> None:
        if not self._quitting:
            self.post("control", action=action)

    # ---------- 热键
    def _start_hotkeys(self) -> None:
        cfg = self.cfg
        self.watcher = HotkeyWatcher(self._on_key_down, self._on_key_up)
        self.watcher.set_keys(cfg.hotkeys())
        self.watcher.start()

    def _on_key_down(self, code: int) -> None:
        self.post("keydown", code=code)

    def _on_key_up(self, code: int) -> None:
        self.post("keyup", code=code)

    def _handle_key_down(self, code: int) -> None:
        cfg = self.cfg
        if code == cfg.hotkey_talk:
            if self._recording_key is None:
                self.controller.talk_down()
                if self.controller.state == "recording":
                    self._recording_key = code
        elif code == cfg.hotkey_play:
            self.controller.play_ready()
        elif code == cfg.hotkey_cancel:
            self._recording_key = None
            self.controller.cancel()

    def _handle_key_up(self, code: int) -> None:
        if code == self._recording_key:
            self._recording_key = None
            self.controller.talk_up()

    def _on_state(self, state: str, note: str) -> None:
        log(f"状态 {state}")
        audio = self.controller.audio
        seconds = audio[0].size / audio[1] if audio is not None else 0.0
        self._ui(lambda: self._render_state(state, note, seconds))

    def _pump(self) -> None:
        self._ui_ready.clear()
        while not self._quitting:
            try:
                fn = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception as exc:
                log(f"界面任务异常: {exc!r}")
        if self._pump_enabled and not self._quitting:
            self.root.after(50, self._pump)

    # ---------- 线程模型：worker 处理事件，Tk 线程只负责界面
    def _ui(self, fn) -> None:
        """把界面操作投递给 Tk 线程执行。"""
        if threading.current_thread() is self._tk_thread:
            try:
                fn()
            except Exception as exc:
                log(f"界面操作异常: {exc!r}")
        else:
            self._ui_queue.put(fn)
            self._ui_ready.set()

    def _worker(self) -> None:
        while True:
            event, payload = self.events.get()
            if event == "shutdown":
                break
            try:
                if not self._quitting:
                    self._dispatch(event, payload)
            except Exception as exc:
                log(f"事件处理异常: {exc!r}")
        self.controller.shutdown()
        self.player.stop()
        self.test_player.stop()

    def _dispatch(self, event: str, payload: dict) -> None:
        if event == "keydown":
            self._handle_key_down(payload["code"])
        elif event == "keyup":
            self._handle_key_up(payload["code"])
        elif event == "control":
            payload["action"]()
        elif event == "open_settings":
            self._ui(self.open_settings)
        elif event == "test_ding":
            self.player.play(make_ding(0.6), 44100, "", volume=1.0)
        elif event == "quit":
            self._ui(self.quit)

    def _render_state(self, state: str, note: str, seconds: float) -> None:
        if self.tray is None:
            return
        cfg = self.cfg
        if state == "recording":
            text = f"{note or '正在听…'}｜松开结束 · {vk_name(cfg.hotkey_cancel)} 取消"
        elif state == "working":
            text = f"处理中…｜{note or '识别 / 合成'}"
        elif state == "ready":
            text = f"{note or '合成好了'}｜按住 {vk_name(cfg.hotkey_play)} 播放 · {seconds:.1f}s"
        elif state == "playing":
            text = note or "正在播放"
        else:
            text = note or f"待机（按住 {vk_name(cfg.hotkey_talk)} 录音）"
        mode = "指令" if cfg.smart_enabled else "复读"
        title = f"{APP_NAME} · {mode}｜{text}"[:120]
        if self.tray.title != title:
            self.tray.title = title

    def apply_config(self, cfg: Config) -> None:
        mode_changed = cfg.smart_enabled != self.cfg.smart_enabled
        self.cfg = self.controller.cfg = cfg
        if self.watcher:
            self.watcher.set_keys(cfg.hotkeys())
        if mode_changed:
            self._on_state(self.controller.state, self.controller.note)
            if self.tray is not None:
                self._ui(self.tray.update_menu)

    def _switch_mode(self, smart: bool) -> None:
        if self.cfg.smart_enabled == smart:
            return
        cfg = replace(self.cfg, smart_enabled=smart)
        try:
            cfg.save()
        except Exception as exc:
            error = f"切换录音模式失败：{exc}"
            log(error)
            self._ui(lambda: messagebox.showerror(APP_NAME, error, parent=self.root))
            return
        self.apply_config(cfg)

        def update_settings():
            if self.settings_win is not None:
                self.settings_win.var_smart.set(smart)

        self._ui(update_settings)

    def open_settings(self) -> None:
        if self.settings_win is not None and getattr(self.settings_win, "win", None) is not None:
            try:
                self.settings_win.win.deiconify()
                self.settings_win.win.lift()
                return
            except Exception:
                self.settings_win = None
        self.settings_win = SettingsWindow(self)

    def quit(self) -> None:
        if self._quitting:
            return
        log("退出")
        self._quitting = True
        try:
            if self.watcher:
                self.watcher.stop()
            self.post("shutdown")
            self._worker_thread.join(timeout=5)
            if self.tray:
                self.tray.stop()
        except Exception:
            pass
        try:
            self.root.quit()
            self.root.destroy()
        except Exception:
            pass

    def run(self) -> None:
        log(f"{APP_NAME} v{VERSION} 启动 (mock={self.mock})")
        if self.cfg.first_run:
            self.root.after(300, self.open_settings)
        if os.environ.get("MINIMAX_CLASSIC_LOOP"):
            self.root.mainloop()
            return
        # Win10 下 Tk 的定时器唤醒偶尔会丢：自己用 dooneevent 驱动，永不阻塞等待。
        self._loop()

    def _loop(self) -> None:
        import _tkinter

        flags = _tkinter.ALL_EVENTS | _tkinter.DONT_WAIT
        while not self._quitting:
            try:
                for _ in range(32):
                    if self._quitting or not self.root.tk.dooneevent(flags):
                        break
            except Exception:
                break
            self._pump()
            if not self._quitting:
                self._ui_ready.wait(0.008 if self.settings_win is not None else 0.025)


# ---------------------------------------------------------------- 自检

def selftest() -> int:
    global CONFIG_PATH, LEGACY_CONFIG_PATH, LOG_PATH
    # 自检不能碰真实的配置/日志（否则会把用户设置覆盖成默认值）
    _tmp = Path(tempfile.mkdtemp(prefix=f"{APP_NAME}-selftest-"))
    CONFIG_PATH = _tmp / "config.json"
    LEGACY_CONFIG_PATH = _tmp / "legacy-config.json"
    LOG_PATH = _tmp / "log.txt"
    failures = []

    def check(name, fn):
        try:
            fn()
            print(f"  ok   {name}")
        except Exception as exc:
            failures.append((name, exc))
            print(f"  FAIL {name}: {exc}")

    def t_config():
        LEGACY_CONFIG_PATH.write_text('{"voice_id":"legacy-voice"}', encoding="utf-8")
        assert Config.load().voice_id == "legacy-voice"
        cfg = Config()
        cfg.save()
        loaded = Config.load()
        assert loaded.tts_model == cfg.tts_model
        assert loaded.hotkey_play == 0x56
        assert loaded.voice_id == cfg.voice_id

    def t_resample():
        x = np.sin(np.linspace(0, 20, 48000)).astype(np.float32)
        y = resample(x, 48000, 16000)
        assert abs(y.size - 16000) <= 1, y.size

    def t_wav():
        pcm = float_to_pcm16(np.sin(np.linspace(0, 50, 32000)).astype(np.float32) * 0.3)
        data = pcm16_to_wav_bytes(pcm, 32000)
        back, rate = _decode_wav(data)
        assert rate == 32000 and back.size == pcm.size

    def t_ding():
        d = make_ding(0.5)
        assert d.size > 0 and float(np.max(np.abs(d))) <= 1.0

    def t_icon():
        assert ICON_PATH.is_file()
        if Image is not None:
            with Image.open(ICON_PATH) as icon:
                assert {(16, 16), (64, 64), (256, 256)} <= icon.ico.sizes()

    def t_vk():
        assert vk_name(0x12) == "Alt" and vk_name(0x56) == "V"

    def t_devices():
        ins, outs = list_input_devices(), list_output_devices()
        assert isinstance(ins, list) and isinstance(outs, list)

    def t_stt_payload():
        body = encode_asr_audio(np.zeros(48000, dtype=np.float32), 48000)
        with wave.open(io.BytesIO(body), "rb") as wf:
            assert wf.getframerate() == 16000 and wf.getnchannels() == 1
            assert wf.getnframes() == 16000 and wf.getsampwidth() == 2

    def t_mock_flow():
        callbacks = queue.Queue()
        cfg = Config(ding_enabled=False, monitor_local=False)
        ctrl = Controller(cfg, lambda *_: None, callbacks.put, mock=True)
        ctrl.recorder = FakeRecorder()
        ctrl.talk_down()
        assert ctrl.state == "recording"
        ctrl.talk_up()
        assert ctrl.state == "working"
        ctrl.cancel()
        assert ctrl.state == "idle" and ctrl.audio is None
        ctrl.talk_down()
        ctrl.talk_up()
        assert ctrl._pending is not None
        deadline = time.monotonic() + 3
        while ctrl.state == "working":
            callbacks.get(timeout=max(0, deadline - time.monotonic()))()
        assert ctrl.state == "ready", ctrl.state
        assert ctrl.audio is not None
        ctrl.cancel()
        assert ctrl.state == "idle" and ctrl.audio is None

    print(f"\n{APP_NAME} 自检")
    check("配置读写", t_config)
    check("重采样 48k→16k", t_resample)
    check("WAV 编解码", t_wav)
    check("提示音生成", t_ding)
    check("应用图标", t_icon)
    check("热键名称", t_vk)
    check("设备枚举", t_devices)
    check("ASR 预处理 16k 单声道", t_stt_payload)
    check("完整状态机（mock）", t_mock_flow)
    print("\n全部通过" if not failures else f"\n{failures}")
    return 0 if not failures else 1


_MUTEX_HANDLE = None
SHOW_EVENT_NAME = f"Local\\{APP_NAME}ShowSettings"


def ensure_single_instance() -> bool:
    """同一时间只允许一个实例（否则会有两份热键监听）。"""
    global _MUTEX_HANDLE
    if os.name != "nt":
        return True
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        _MUTEX_HANDLE = kernel32.CreateMutexW(None, False, f"Local\\{APP_NAME}Background")
        return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS
    except Exception:
        return True


def signal_existing_instance() -> bool:
    """告诉已在运行的那个实例：把设置窗口打开。"""
    if os.name != "nt":
        return False
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle = kernel32.CreateEventW(None, False, False, SHOW_EVENT_NAME)
        if not handle:
            return False
        kernel32.SetEvent(handle)
        kernel32.CloseHandle(handle)
        return True
    except Exception:
        return False


def main(argv: list[str]) -> int:
    enable_dpi_awareness()
    if "--selftest" in argv:
        return selftest()
    if not ensure_single_instance():
        if not signal_existing_instance():
            ctypes.windll.user32.MessageBoxW(None, f"{APP_NAME} 已经在后台运行。", APP_NAME, 0x40)
        return 0
    if "--debug-stacks" in argv:
        import faulthandler
        faulthandler.dump_traceback_later(0.5, repeat=True)
    cfg = Config.load()
    mock = "--mock" in argv
    try:
        app = BackgroundApp(cfg, mock=mock)
    except Exception as exc:
        log(f"启动失败: {exc}")
        ctypes.windll.user32.MessageBoxW(None, f"启动失败：{exc}", APP_NAME, 0x10)
        return 1
    if "--fake-mic" in argv:
        app.controller.recorder = FakeRecorder()
    if "--settings" in argv:
        app.root.after(400, app.open_settings)
    if "--autodemo" in argv:
        app.root.after(600, lambda: app._control(lambda: app.controller.set_state("ready", note="演示：按 V 播放示例")))
    app.run()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
