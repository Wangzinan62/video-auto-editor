# -*- coding: utf-8 -*-
"""数据模型与分镜任务表/项目配置解析。只用标准库。"""
import csv
import json
import re
from dataclasses import dataclass, field, asdict
from pathlib import Path


def parse_time(value, default=None):
    """把秒数 / MM:SS / HH:MM:SS.mmm 解析为 float 秒。空值返回 default。"""
    if value is None or (isinstance(value, str) and value.strip() == ""):
        return default
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip().replace(",", ".")
    if ":" not in s:
        return float(s)
    parts = s.split(":")
    sec = 0.0
    for p in parts:
        sec = sec * 60 + float(p)
    return sec


def fmt_time(sec):
    sec = max(0.0, float(sec))
    h = int(sec // 3600); m = int((sec % 3600) // 60); s = sec % 60
    return f"{h:02d}:{m:02d}:{s:06.3f}"


@dataclass
class Shot:
    shot_id: str
    order: int
    file: str
    start: float = 0.0
    end: float = None          # 与 duration 二选一；end 优先
    duration: float = None
    transition: str = "cut"    # 进入本镜的转场: cut/fade/fadeblack/fadewhite/slideleft/... (xfade 名)
    transition_duration: float = 0.5
    subtitle_text: str = ""
    notes: str = ""

    @property
    def dur(self):
        if self.end is not None:
            return self.end - self.start
        return self.duration

    def to_dict(self):
        return asdict(self)


@dataclass
class Project:
    name: str = "未命名项目"
    width: int = 720
    height: int = 1280
    fps: int = 60
    encoder: str = "auto"      # auto / libx264 / h264_nvenc
    crf: int = 19
    preset: str = "medium"
    audio_sample_rate: int = 48000
    loudnorm: bool = True
    loudnorm_i: float = -16.0
    loudnorm_tp: float = -1.5
    loudnorm_lra: float = 11.0
    storyboard: str = "storyboard.csv"
    subtitle_file: str = ""
    subtitle_mode: str = "burn"   # burn / soft / none
    subtitle_font: str = "Noto Sans CJK SC"
    subtitle_font_size: int = 28
    subtitle_margin_v: int = 60
    bgm_file: str = ""
    bgm_volume: float = 0.25
    ambience_file: str = ""
    ambience_volume: float = 0.3
    sfx: list = field(default_factory=list)        # [{file, at, volume}]
    beat_points: list = field(default_factory=list)  # 秒，成片时间轴
    beat_duck: bool = True       # 卡点处 BGM 短暂压低
    snap_to_beats: bool = False  # 可选：切点吸附到最近卡点（默认关，不擅改分镜时长）
    output_name: str = "成片.mp4"
    work_dir_name: str = "_vae_work"

    @classmethod
    def load(cls, project_dir):
        project_dir = Path(project_dir)
        cfg_path = project_dir / "project.json"
        data = {}
        if cfg_path.exists():
            data = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
        known = {f for f in cls.__dataclass_fields__}
        unknown = set(data) - known
        if unknown:
            raise ValueError(f"project.json 有未知字段: {sorted(unknown)}")
        return cls(**data)

    def save(self, project_dir):
        p = Path(project_dir) / "project.json"
        p.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")
        return p


def _shot_from_row(row, idx):
    def g(*names):
        for n in names:
            if n in row and row[n] not in (None, ""):
                return row[n]
        return ""
    shot_id = str(g("shot_id", "镜头编号", "编号", "id") or f"{idx+1:02d}").strip()
    order_raw = g("order", "顺序", "序号")
    try:
        order = int(float(order_raw)) if str(order_raw).strip() else idx + 1
    except ValueError:
        order = idx + 1
    return Shot(
        shot_id=shot_id,
        order=order,
        file=str(g("file", "素材文件", "文件", "素材")).strip(),
        start=parse_time(g("start", "起始", "开始", "入点"), 0.0),
        end=parse_time(g("end", "结束", "出点"), None),
        duration=parse_time(g("duration", "时长"), None),
        transition=(str(g("transition", "转场") or "cut").strip().lower()),
        transition_duration=parse_time(g("transition_duration", "转场时长"), 0.5),
        subtitle_text=str(g("subtitle_text", "字幕", "台词") or "").strip(),
        notes=str(g("notes", "备注") or "").strip(),
    )


def load_storyboard(path):
    """读取 CSV 或 JSON 分镜任务表，返回按 order 排序的 Shot 列表。"""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"分镜任务表不存在: {path}")
    if path.suffix.lower() == ".json":
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        rows = data["shots"] if isinstance(data, dict) else data
        shots = [_shot_from_row(r, i) for i, r in enumerate(rows)]
    else:
        text = path.read_text(encoding="utf-8-sig")
        # 自动嗅探分隔符（逗号/制表符/分号）
        sample = text[:2048]
        delim = max([",", "\t", ";"], key=sample.count)
        reader = csv.DictReader(text.splitlines(), delimiter=delim)
        shots = [_shot_from_row(r, i) for i, r in enumerate(reader)
                 if any((v or "").strip() for v in r.values() if isinstance(v, str))]
    shots.sort(key=lambda s: (s.order, s.shot_id))
    return shots


def save_storyboard_csv(shots, path):
    fields = ["shot_id", "order", "file", "start", "end", "duration",
              "transition", "transition_duration", "subtitle_text", "notes"]
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for s in shots:
            d = s.to_dict()
            w.writerow({k: ("" if d[k] is None else d[k]) for k in fields})


# ---------------- SRT ----------------
_SRT_TIME = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)")


def parse_srt(path):
    """返回 [{index,start,end,text}]，时间单位秒。"""
    text = Path(path).read_text(encoding="utf-8-sig")
    entries = []
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = [l for l in block.splitlines() if l.strip()]
        if not lines:
            continue
        m = None
        for i, line in enumerate(lines):
            m = _SRT_TIME.search(line)
            if m:
                idx = i
                break
        if not m:
            continue
        g = [int(x) for x in m.groups()]
        start = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000
        end = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000
        entries.append({"start": start, "end": end,
                        "text": "\n".join(lines[idx + 1:])})
    entries.sort(key=lambda e: e["start"])
    return entries


def write_srt(entries, path):
    out = []
    for i, e in enumerate(entries, 1):
        out.append(f"{i}\n{fmt_time(e['start']).replace('.', ',')} --> "
                   f"{fmt_time(e['end']).replace('.', ',')}\n{e['text']}\n")
    Path(path).write_text("\n".join(out), encoding="utf-8")
