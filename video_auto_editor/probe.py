# -*- coding: utf-8 -*-
"""ffprobe 探测、文件指纹、编码器选择。"""
import hashlib
import json
import shutil
import subprocess
from pathlib import Path


def require_tools():
    missing = [t for t in ("ffmpeg", "ffprobe") if shutil.which(t) is None]
    if missing:
        raise RuntimeError(
            f"找不到 {missing}。请安装 FFmpeg 并加入 PATH："
            "Windows 可从 https://www.gyan.dev/ffmpeg/builds/ 下载，"
            "或 winget install Gyan.FFmpeg")


def run(cmd, log=None, cwd=None):
    """运行命令，失败抛错并带 stderr 尾部。cmd 为 list。"""
    if log:
        log("CMD: " + " ".join(str(c) for c in cmd))
    p = subprocess.run([str(c) for c in cmd], capture_output=True, text=True,
                       cwd=str(cwd) if cwd else None)
    if p.returncode != 0:
        tail = (p.stderr or p.stdout or "")[-3000:]
        raise RuntimeError(f"命令失败({p.returncode}): {cmd[0]}\n{tail}")
    return p


def probe(path):
    """返回 dict: duration,size,video{...}|None,audio{...}|None。失败抛错。"""
    p = subprocess.run(
        ["ffprobe", "-v", "error", "-show_format", "-show_streams",
         "-of", "json", str(path)],
        capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"ffprobe 失败: {path}\n{(p.stderr or '')[-1000:]}")
    data = json.loads(p.stdout)
    fmt = data.get("format", {})
    video = audio = None
    for s in data.get("streams", []):
        if s.get("codec_type") == "video" and video is None:
            fps = 0.0
            rate = s.get("avg_frame_rate") or s.get("r_frame_rate") or "0/1"
            try:
                n, d = rate.split("/")
                fps = float(n) / float(d) if float(d) else 0.0
            except Exception:
                pass
            video = {"codec": s.get("codec_name"), "width": s.get("width"),
                     "height": s.get("height"), "fps": round(fps, 3),
                     "pix_fmt": s.get("pix_fmt")}
        elif s.get("codec_type") == "audio" and audio is None:
            audio = {"codec": s.get("codec_name"),
                     "sample_rate": int(s.get("sample_rate") or 0),
                     "channels": s.get("channels")}
    return {"duration": float(fmt.get("duration") or 0),
            "size": int(fmt.get("size") or 0),
            "format": fmt.get("format_name"),
            "video": video, "audio": audio}


def decode_check(path, seconds=1.0):
    """解码开头若干秒验证素材未损坏。返回 (ok, 错误信息)。"""
    p = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-t", str(seconds),
         "-f", "null", "-"], capture_output=True, text=True)
    return p.returncode == 0, (p.stderr or "")[-500:]


def file_fingerprint(path):
    """快速指纹：大小 + mtime + 头尾各 1MB 的 sha256。用于断点续跑判断。"""
    path = Path(path)
    st = path.stat()
    h = hashlib.sha256()
    h.update(str(st.st_size).encode())
    with open(path, "rb") as f:
        h.update(f.read(1024 * 1024))
        if st.st_size > 2 * 1024 * 1024:
            f.seek(-1024 * 1024, 2)
            h.update(f.read(1024 * 1024))
    return f"{st.st_size}:{int(st.st_mtime)}:{h.hexdigest()[:16]}"


_encoder_cache = {}


def pick_encoder(preference="auto", log=None):
    """auto 时实测 NVENC 能否真编码（NVENC when available, falls back to libx264 without a discrete GPU）。"""
    if preference in ("libx264", "h264_nvenc"):
        return preference
    if "auto" in _encoder_cache:
        return _encoder_cache["auto"]
    chosen = "libx264"
    p = subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
         "color=black:s=256x256:r=30", "-frames:v", "5",
         "-c:v", "h264_nvenc", "-f", "null", "-"],
        capture_output=True, text=True)
    if p.returncode == 0:
        chosen = "h264_nvenc"
    _encoder_cache["auto"] = chosen
    if log:
        log(f"编码器 auto 选择: {chosen}")
    return chosen


def encoder_args(encoder, crf, preset):
    if encoder == "h264_nvenc":
        # NVENC 用 cq 近似 crf；preset 映射到 p1..p7
        pmap = {"ultrafast": "p1", "superfast": "p2", "veryfast": "p3",
                "faster": "p4", "fast": "p4", "medium": "p5",
                "slow": "p6", "slower": "p7", "veryslow": "p7"}
        return ["-c:v", "h264_nvenc", "-preset", pmap.get(preset, "p5"),
                "-rc", "vbr", "-cq", str(crf), "-b:v", "0"]
    return ["-c:v", "libx264", "-preset", preset, "-crf", str(crf)]
