# -*- coding: utf-8 -*-
"""核心引擎：关卡1/2 检查、逐镜标准化、拼接转场、字幕、混音、卡点、替换、断点续跑。

原则：原始素材只读引用，永不覆盖/删除；所有中间文件写项目 _vae_work/；
成片写 output/。状态文件 _vae_work/state.json 记录每镜指纹，未变的镜跳过。
"""
import hashlib
import json
import shutil
import time
from pathlib import Path

from .models import Project, load_storyboard, save_storyboard_csv, parse_srt, write_srt, fmt_time
from .probe import probe, decode_check, file_fingerprint, pick_encoder, encoder_args, run, require_tools

XFADE_TYPES = {"fade", "fadeblack", "fadewhite", "slideleft", "slideright",
               "slideup", "slidedown", "wipeleft", "wiperight", "wipeup",
               "wipedown", "circleopen", "circleclose", "dissolve",
               "pixelize", "smoothleft", "smoothright", "smoothup", "smoothdown"}
CUT_NAMES = {"cut", "hard", "硬切", "none", ""}


class Logger:
    def __init__(self, log_file=None, echo=print):
        self.lines = []
        self.log_file = Path(log_file) if log_file else None
        self.echo = echo
        if self.log_file:
            self.log_file.parent.mkdir(parents=True, exist_ok=True)

    def __call__(self, msg):
        line = f"[{time.strftime('%H:%M:%S')}] {msg}"
        self.lines.append(line)
        if self.echo:
            self.echo(line)
        if self.log_file:
            with open(self.log_file, "a", encoding="utf-8") as f:
                f.write(line + "\n")


def resolve(project_dir, maybe_rel):
    p = Path(maybe_rel)
    return p if p.is_absolute() else Path(project_dir) / p


def load_project(project_dir):
    project_dir = Path(project_dir).resolve()
    proj = Project.load(project_dir)
    shots = load_storyboard(resolve(project_dir, proj.storyboard))
    return project_dir, proj, shots


# ---------------- 关卡 1：素材完整性 ----------------
def gate1_materials(project_dir, proj, shots, log):
    issues, warnings, infos = [], [], []
    seen_ids, seen_files = {}, {}
    for s in shots:
        if s.shot_id in seen_ids:
            issues.append(f"镜头编号重复: {s.shot_id}")
        seen_ids[s.shot_id] = True
        if not s.file:
            issues.append(f"镜{s.shot_id}: 未填素材文件")
            continue
        path = resolve(project_dir, s.file)
        if not path.exists():
            issues.append(f"镜{s.shot_id}: 素材缺失 {s.file}")
            continue
        try:
            info = probe(path)
        except Exception as e:
            issues.append(f"镜{s.shot_id}: 素材损坏/无法探测 {s.file} ({e})")
            continue
        if not info["video"]:
            issues.append(f"镜{s.shot_id}: 无视频流 {s.file}")
            continue
        ok, err = decode_check(path)
        if not ok:
            issues.append(f"镜{s.shot_id}: 解码失败疑似损坏 {s.file} {err}")
        end = s.end if s.end is not None else s.start + (s.duration or 0)
        if end > info["duration"] + 0.05:
            issues.append(f"镜{s.shot_id}: 出点{end:.2f}s 超过素材时长{info['duration']:.2f}s")
        if s.dur is None or s.dur <= 0:
            issues.append(f"镜{s.shot_id}: 时长无效（end/duration 未填或<=0）")
        key = (str(path), round(s.start, 3), round(end, 3))
        if key in seen_files:
            warnings.append(f"镜{s.shot_id} 与镜{seen_files[key]} 使用同一素材同一区间（重复）")
        seen_files[key] = s.shot_id
        infos.append({"shot_id": s.shot_id, "file": s.file,
                      "duration": round(info["duration"], 3),
                      "video": info["video"], "has_audio": bool(info["audio"])})
        if not info["audio"]:
            warnings.append(f"镜{s.shot_id}: 素材无音轨，将补静音")
    # 编号缺号提示（纯数字编号时）
    nums = sorted(int(s.shot_id) for s in shots if s.shot_id.isdigit())
    if nums:
        missing = [n for n in range(nums[0], nums[-1] + 1) if n not in nums]
        if missing:
            warnings.append(f"镜头编号缺号: {missing}")
    log(f"关卡1 素材完整性: {'通过' if not issues else '不通过'} "
        f"(问题{len(issues)} 警告{len(warnings)})")
    return {"gate": 1, "name": "素材完整性", "passed": not issues,
            "issues": issues, "warnings": warnings, "shots": infos}


# ---------------- 关卡 2：顺序/时长/字幕/音频时间轴 ----------------
def timeline(shots):
    """计算每镜在成片时间轴的起止（扣除 xfade 重叠）。"""
    rows, t = [], 0.0
    for i, s in enumerate(shots):
        dur = s.dur or 0
        trans = s.transition if i > 0 else "cut"
        td = s.transition_duration if trans not in CUT_NAMES else 0.0
        start_out = t - td if i > 0 else 0.0
        rows.append({"shot_id": s.shot_id, "order": s.order, "duration": round(dur, 3),
                     "out_start": round(start_out, 3),
                     "out_end": round(start_out + dur, 3),
                     "transition_in": trans, "transition_duration": td})
        t = start_out + dur
    return rows, round(t, 3)


def gate2_timeline(project_dir, proj, shots, log):
    issues, warnings = [], []
    orders = [s.order for s in shots]
    if len(set(orders)) != len(orders):
        issues.append(f"order 顺序号重复: {orders}")
    for s in shots:
        if s.transition not in CUT_NAMES and s.transition not in XFADE_TYPES:
            issues.append(f"镜{s.shot_id}: 未知转场 '{s.transition}'")
        if s.transition not in CUT_NAMES and s.dur and s.transition_duration >= s.dur:
            issues.append(f"镜{s.shot_id}: 转场时长>={s.transition_duration}s 不小于镜头时长")
    rows, total = timeline(shots)
    # 字幕时间轴
    sub_entries = []
    if proj.subtitle_file:
        sp = resolve(project_dir, proj.subtitle_file)
        if not sp.exists():
            issues.append(f"字幕文件缺失: {proj.subtitle_file}")
        else:
            sub_entries = parse_srt(sp)
            if not sub_entries:
                warnings.append("字幕文件无有效条目")
            for i, e in enumerate(sub_entries):
                if e["end"] <= e["start"]:
                    issues.append(f"字幕第{i+1}条结束<=开始")
                if e["end"] > total + 0.5:
                    warnings.append(f"字幕第{i+1}条结束{e['end']:.1f}s 超出成片{total:.1f}s")
                if i and e["start"] < sub_entries[i-1]["end"] - 0.01:
                    warnings.append(f"字幕第{i}与{i+1}条时间重叠")
    # 音频文件
    for label, f in [("BGM", proj.bgm_file), ("环境音", proj.ambience_file)]:
        if f and not resolve(project_dir, f).exists():
            issues.append(f"{label}文件缺失: {f}")
    for i, sfx in enumerate(proj.sfx):
        if not resolve(project_dir, sfx.get("file", "")).exists():
            issues.append(f"音效{i+1}文件缺失: {sfx.get('file')}")
        if float(sfx.get("at", 0)) > total:
            warnings.append(f"音效{i+1}时间点超出成片时长")
    for b in proj.beat_points:
        if b < 0 or b > total:
            warnings.append(f"卡点 {b}s 超出成片范围 0-{total}s")
    log(f"关卡2 时间轴: {'通过' if not issues else '不通过'} 成片预计{total}s "
        f"(问题{len(issues)} 警告{len(warnings)})")
    return {"gate": 2, "name": "顺序/时长/字幕/音频时间轴", "passed": not issues,
            "issues": issues, "warnings": warnings,
            "timeline": rows, "total_duration": total,
            "subtitle_count": len(sub_entries)}


def check(project_dir, log):
    require_tools()
    project_dir, proj, shots = load_project(project_dir)
    g1 = gate1_materials(project_dir, proj, shots, log)
    g2 = gate2_timeline(project_dir, proj, shots, log)
    return {"project": proj.name, "gates": [g1, g2],
            "passed": g1["passed"] and g2["passed"]}


# ---------------- 逐镜标准化（断点续跑） ----------------
def _params_hash(proj, shot, encoder):
    raw = json.dumps({"w": proj.width, "h": proj.height, "fps": proj.fps,
                      "enc": encoder, "crf": proj.crf, "preset": proj.preset,
                      "sr": proj.audio_sample_rate, "shot": shot.to_dict()},
                     sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def render_shots(project_dir, proj, shots, log, force=False, progress=None):
    work = project_dir / proj.work_dir_name
    shots_dir = work / "shots"
    shots_dir.mkdir(parents=True, exist_ok=True)
    state_path = work / "state.json"
    state = {}
    if state_path.exists():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except Exception:
            state = {}
    encoder = pick_encoder(proj.encoder, log)
    outputs, records = [], []
    for i, s in enumerate(shots):
        src = resolve(project_dir, s.file)
        out = shots_dir / f"shot_{s.order:03d}_{s.shot_id}.mp4"
        fp = file_fingerprint(src)
        ph = _params_hash(proj, s, encoder)
        prev = state.get(s.shot_id, {})
        if (not force and out.exists() and prev.get("fingerprint") == fp
                and prev.get("params_hash") == ph):
            log(f"镜{s.shot_id}: 已完成且未变化，跳过（断点续跑）")
            records.append({"shot_id": s.shot_id, "action": "skipped",
                            "output": str(out)})
            outputs.append(out)
            if progress:
                progress(i + 1, len(shots), f"镜{s.shot_id} 跳过")
            continue
        info = probe(src)
        vf = (f"scale={proj.width}:{proj.height}:force_original_aspect_ratio=decrease,"
              f"pad={proj.width}:{proj.height}:(ow-iw)/2:(oh-ih)/2,"
              f"fps={proj.fps},setsar=1,format=yuv420p")
        cmd = ["ffmpeg", "-y", "-v", "error", "-ss", f"{s.start:.3f}",
               "-i", str(src)]
        if info["audio"]:
            cmd += ["-map", "0:v:0", "-map", "0:a:0"]
            af = f"aresample={proj.audio_sample_rate},aformat=channel_layouts=stereo"
        else:
            cmd += ["-f", "lavfi", "-i",
                    f"anullsrc=channel_layout=stereo:sample_rate={proj.audio_sample_rate}",
                    "-map", "0:v:0", "-map", "1:a:0"]
            af = f"aresample={proj.audio_sample_rate}"
        cmd += ["-t", f"{s.dur:.3f}", "-vf", vf, "-af", af,
                *encoder_args(encoder, proj.crf, proj.preset),
                "-r", str(proj.fps), "-c:a", "aac", "-b:a", "192k",
                "-video_track_timescale", "90000", str(out)]
        log(f"镜{s.shot_id}: 渲染 {s.file} [{s.start:.2f}-{s.start + s.dur:.2f}s] -> {out.name}")
        run(cmd, log=None)
        state[s.shot_id] = {"fingerprint": fp, "params_hash": ph,
                            "output": str(out), "done_at": time.strftime("%Y-%m-%d %H:%M:%S")}
        state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2),
                              encoding="utf-8")
        records.append({"shot_id": s.shot_id, "action": "rendered",
                        "output": str(out)})
        outputs.append(out)
        if progress:
            progress(i + 1, len(shots), f"镜{s.shot_id} 完成")
    return outputs, records, encoder


# ---------------- 拼接 + 转场 ----------------
def concat_shots(proj, shots, shot_files, work, log, encoder):
    joined = work / "joined.mp4"
    has_xfade = any(s.transition not in CUT_NAMES for s in shots[1:])
    if not has_xfade:
        lst = work / "concat_list.txt"
        lst.write_text("\n".join(f"file '{p.resolve()}'" for p in shot_files),
                       encoding="utf-8")
        run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
             "-i", str(lst), "-c", "copy", str(joined)])
        log(f"拼接: {len(shot_files)}镜硬切 concat（流拷贝）")
        return joined
    # xfade 链
    inputs = []
    for p in shot_files:
        inputs += ["-i", str(p)]
    # xfade 链必须先统一 timebase，否则后续转场时间戳错乱截断视频
    filters = [f"[{i}:v]settb=AVTB,fps={proj.fps}[vin{i}]"
               for i in range(len(shots))]
    v_label, a_label = "vin0", "0:a"
    offset = shots[0].dur
    for i in range(1, len(shots)):
        s = shots[i]
        td = s.transition_duration if s.transition not in CUT_NAMES else 0.0
        trans = s.transition if s.transition in XFADE_TYPES else "fade"
        if td <= 0:
            td = 0.01
        offset -= td
        v_out, a_out = f"v{i}", f"a{i}"
        filters.append(f"[{v_label}][vin{i}]xfade=transition={trans}:"
                       f"duration={td:.3f}:offset={offset:.3f}[{v_out}]")
        filters.append(f"[{a_label}][{i}:a]acrossfade=d={td:.3f}[{a_out}]")
        v_label, a_label = v_out, a_out
        offset += s.dur
    cmd = ["ffmpeg", "-y", "-v", "error", *inputs,
           "-filter_complex", ";".join(filters),
           "-map", f"[{v_label}]", "-map", f"[{a_label}]",
           *encoder_args(encoder, proj.crf, proj.preset),
           "-r", str(proj.fps), "-c:a", "aac", "-b:a", "192k", str(joined)]
    run(cmd)
    log(f"拼接: {len(shot_files)}镜含 xfade 转场")
    return joined


# ---------------- 字幕 / 混音 / 响度 / 卡点 ----------------
def build_subtitle(project_dir, proj, shots, work, log):
    """返回 (srt_path|None)。无字幕文件但分镜表有 subtitle_text 时自动生成。"""
    if proj.subtitle_mode == "none":
        return None
    if proj.subtitle_file:
        return resolve(project_dir, proj.subtitle_file)
    if any(s.subtitle_text for s in shots):
        rows, _ = timeline(shots)
        entries = [{"start": r["out_start"] + 0.05,
                    "end": r["out_end"] - 0.05,
                    "text": s.subtitle_text}
                   for s, r in zip(shots, rows) if s.subtitle_text]
        p = work / "auto_subtitles.srt"
        write_srt(entries, p)
        log(f"字幕: 由分镜表 subtitle_text 生成 {len(entries)} 条 -> {p.name}")
        return p
    return None


def _escape_filter_path(p):
    return str(p).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def final_mix(project_dir, proj, joined, srt_path, work, log, encoder):
    out = work / "final_mixed.mp4"
    inputs = ["-i", str(joined)]
    audio_labels = ["[0:a]"]
    filters = []
    idx = 1
    total = probe(joined)["duration"]
    # BGM（循环铺满，卡点 ducking）
    if proj.bgm_file:
        inputs += ["-stream_loop", "-1", "-i",
                   str(resolve(project_dir, proj.bgm_file))]
        vol = f"volume={proj.bgm_volume}"
        if proj.beat_duck and proj.beat_points:
            # 表达式内逗号必须转义，否则被滤镜解析器当参数分隔符
            cond = "+".join(f"between(t\\,{b:.3f}\\,{b + 0.35:.3f})"
                            for b in proj.beat_points)
            vol += f",volume=if(gt({cond}\\,0)\\,0.35\\,1):eval=frame"
        filters.append(f"[{idx}:a]atrim=0:{total:.3f},asetpts=PTS-STARTPTS,"
                       f"aresample={proj.audio_sample_rate},{vol}[bgm]")
        audio_labels.append("[bgm]")
        idx += 1
    if proj.ambience_file:
        inputs += ["-stream_loop", "-1", "-i",
                   str(resolve(project_dir, proj.ambience_file))]
        filters.append(f"[{idx}:a]atrim=0:{total:.3f},asetpts=PTS-STARTPTS,"
                       f"aresample={proj.audio_sample_rate},"
                       f"volume={proj.ambience_volume}[amb]")
        audio_labels.append("[amb]")
        idx += 1
    for i, sfx in enumerate(proj.sfx):
        inputs += ["-i", str(resolve(project_dir, sfx["file"]))]
        delay_ms = int(float(sfx.get("at", 0)) * 1000)
        filters.append(f"[{idx}:a]aresample={proj.audio_sample_rate},"
                       f"volume={float(sfx.get('volume', 1.0))},"
                       f"adelay={delay_ms}|{delay_ms}[sfx{i}]")
        audio_labels.append(f"[sfx{i}]")
        idx += 1
    # 混音 + 响度统一 + 限幅防爆音
    # loudnorm 内部升采样，之后必须 aresample 回目标采样率
    loud = (f"loudnorm=I={proj.loudnorm_i}:TP={proj.loudnorm_tp}:"
            f"LRA={proj.loudnorm_lra},aresample={proj.audio_sample_rate},"
            if proj.loudnorm else "")
    if len(audio_labels) > 1:
        filters.append("".join(audio_labels) +
                       f"amix=inputs={len(audio_labels)}:duration=first:"
                       f"dropout_transition=0:normalize=0,{loud}alimiter=limit=0.95[aout]")
    else:
        filters.append(f"[0:a]{loud}alimiter=limit=0.95[aout]")
    # 视频：烧录字幕或直通
    if srt_path and proj.subtitle_mode == "burn":
        style = (f"FontName={proj.subtitle_font},FontSize={proj.subtitle_font_size},"
                 f"PrimaryColour=&HFFFFFF,OutlineColour=&H000000,Outline=2,"
                 f"Alignment=2,MarginV={proj.subtitle_margin_v}")
        filters.append(f"[0:v]subtitles='{_escape_filter_path(srt_path.resolve())}'"
                       f":force_style='{style}'[vout]")
        vmap = "[vout]"
    else:
        vmap = "0:v"
    cmd = ["ffmpeg", "-y", "-v", "error", *inputs]
    if filters:
        cmd += ["-filter_complex", ";".join(filters)]
    cmd += ["-map", vmap, "-map", "[aout]"]
    if vmap == "0:v":
        cmd += ["-c:v", "copy"]
    else:
        cmd += [*encoder_args(encoder, proj.crf, proj.preset), "-r", str(proj.fps)]
    cmd += ["-c:a", "aac", "-b:a", "192k", "-shortest", str(out)]
    run(cmd)
    log(f"混音完成: BGM={'有' if proj.bgm_file else '无'} "
        f"环境音={'有' if proj.ambience_file else '无'} 音效{len(proj.sfx)}个 "
        f"loudnorm={'开' if proj.loudnorm else '关'} 卡点{proj.beat_points}")
    # 软字幕
    if srt_path and proj.subtitle_mode == "soft":
        soft = work / "final_softsub.mp4"
        run(["ffmpeg", "-y", "-v", "error", "-i", str(out), "-i", str(srt_path),
             "-map", "0", "-map", "1", "-c", "copy", "-c:s", "mov_text",
             "-metadata:s:s:0", "language=zho", str(soft)])
        log("字幕: 软字幕轨 mov_text 已封装")
        return soft
    if srt_path and proj.subtitle_mode == "burn":
        log("字幕: 已烧录")
    return out


# ---------------- 主渲染 ----------------
def render(project_dir, log, force=False, progress=None):
    require_tools()
    project_dir, proj, shots = load_project(project_dir)
    work = project_dir / proj.work_dir_name
    work.mkdir(parents=True, exist_ok=True)
    g1 = gate1_materials(project_dir, proj, shots, log)
    g2 = gate2_timeline(project_dir, proj, shots, log)
    if not (g1["passed"] and g2["passed"]):
        raise RuntimeError("关卡1/2 未通过，停止渲染。问题: " +
                           "; ".join(g1["issues"] + g2["issues"]))
    if proj.snap_to_beats and proj.beat_points:
        _snap_to_beats(shots, proj.beat_points, log)
    shot_files, records, encoder = render_shots(
        project_dir, proj, shots, log, force=force, progress=progress)
    joined = concat_shots(proj, shots, shot_files, work, log, encoder)
    srt_path = build_subtitle(project_dir, proj, shots, work, log)
    mixed = final_mix(project_dir, proj, joined, srt_path, work, log, encoder)
    out_dir = project_dir / "output"
    out_dir.mkdir(exist_ok=True)
    final = out_dir / proj.output_name
    shutil.copy2(mixed, final)
    info = probe(final)
    rows, total = timeline(shots)
    edit_log = {
        "project": proj.name,
        "rendered_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "encoder": encoder,
        "target": {"width": proj.width, "height": proj.height, "fps": proj.fps},
        "output": str(final),
        "output_probe": info,
        "expected_duration": total,
        "beat_points": proj.beat_points,
        "shots": [{**r, **{k: rec[k] for k in ("action",) if k in rec},
                   "source": s.file, "src_start": s.start,
                   "src_end": round(s.start + s.dur, 3)}
                  for r, s, rec in zip(rows, shots, records)],
        "gates": [g1, g2],
    }
    (work / "edit_log.json").write_text(
        json.dumps(edit_log, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "剪辑记录.json").write_text(
        json.dumps(edit_log, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_edit_log_md(edit_log, out_dir / "剪辑记录.md")
    log(f"成片: {final} 时长{info['duration']:.2f}s "
        f"{info['video']['width']}x{info['video']['height']} "
        f"{info['video']['fps']}fps 大小{info['size']/1024/1024:.2f}MB")
    return {"output": str(final), "probe": info, "edit_log": edit_log,
            "records": records}


def _snap_to_beats(shots, beats, log):
    """可选：把切点吸附到 ±0.5s 内最近卡点（调整上一镜时长）。默认关。"""
    t = 0.0
    for s in shots[:-1]:
        t += s.dur
        near = [b for b in beats if abs(b - t) <= 0.5]
        if near:
            delta = min(near, key=lambda b: abs(b - t)) - t
            if s.end is not None:
                s.end += delta
            else:
                s.duration += delta
            log(f"卡点吸附: 镜{s.shot_id} 时长调整 {delta:+.3f}s，切点对齐 {t + delta:.3f}s")
            t += delta


def _write_edit_log_md(edit_log, path):
    lines = [f"# 剪辑记录 — {edit_log['project']}", "",
             f"- 渲染时间: {edit_log['rendered_at']}",
             f"- 编码器: {edit_log['encoder']}",
             f"- 成片: {edit_log['output']}",
             f"- 预计时长: {edit_log['expected_duration']}s", "",
             "| 镜号 | 素材 | 源区间 | 成片区间 | 转场 | 动作 |",
             "|---|---|---|---|---|---|"]
    for s in edit_log["shots"]:
        lines.append(f"| {s['shot_id']} | {s['source']} | "
                     f"{fmt_time(s['src_start'])}-{fmt_time(s['src_end'])} | "
                     f"{fmt_time(s['out_start'])}-{fmt_time(s['out_end'])} | "
                     f"{s['transition_in']} | {s.get('action','')} |")
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------- 镜头替换 ----------------
def replace_shot(project_dir, shot_id, new_file, log, new_start=None, new_end=None):
    """替换指定镜头素材：备份分镜表、更新该行、失效该镜状态、重合成。
    其余镜头靠断点续跑跳过，只重做该镜+拼接混音。"""
    project_dir, proj, shots = load_project(project_dir)
    target = [s for s in shots if s.shot_id == str(shot_id)]
    if not target:
        raise ValueError(f"找不到镜头 {shot_id}，现有: {[s.shot_id for s in shots]}")
    s = target[0]
    sb_path = resolve(project_dir, proj.storyboard)
    backup = sb_path.with_suffix(sb_path.suffix + f".bak-{time.strftime('%Y%m%d%H%M%S')}")
    shutil.copy2(sb_path, backup)
    log(f"分镜表已备份: {backup.name}")
    old = s.file
    s.file = new_file
    if new_start is not None:
        s.start = new_start
    if new_end is not None:
        s.end = new_end
        s.duration = None
    if sb_path.suffix.lower() == ".json":
        sb_path.write_text(json.dumps({"shots": [x.to_dict() for x in shots]},
                                      ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        save_storyboard_csv(shots, sb_path)
    # 失效该镜状态
    state_path = project_dir / proj.work_dir_name / "state.json"
    if state_path.exists():
        state = json.loads(state_path.read_text(encoding="utf-8"))
        state.pop(s.shot_id, None)
        state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2),
                              encoding="utf-8")
    log(f"镜{s.shot_id} 素材替换: {old} -> {new_file}，开始重合成（其余镜跳过）")
    return render(project_dir, log)


def init_project(project_dir, name="未命名项目", log=print):
    project_dir = Path(project_dir)
    for sub in ("assets", "output", "_vae_work"):
        (project_dir / sub).mkdir(parents=True, exist_ok=True)
    proj = Project(name=name)
    if not (project_dir / "project.json").exists():
        proj.save(project_dir)
    sb = project_dir / "storyboard.csv"
    if not sb.exists():
        sb.write_text(
            "shot_id,order,file,start,end,duration,transition,transition_duration,subtitle_text,notes\n"
            "01,1,assets/01.mp4,0,6,,cut,0.5,第一句字幕,\n"
            "02,2,assets/02.mp4,0,6,,fade,0.5,第二句字幕,\n",
            encoding="utf-8-sig")
    log(f"项目已初始化: {project_dir}（project.json + storyboard.csv + assets/output）")
    return project_dir
