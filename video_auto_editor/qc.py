# -*- coding: utf-8 -*-
"""关卡3 技术质检 + 关卡4 内容初审。

铁律：技术检测（FFmpeg 滤镜实测）与 AI/人工视觉判断明确分开；
人物一致性、剧情、口型等无法靠滤镜准确判断的，一律标“待人工审核”，
禁止虚报通过。关卡4 只提供抽帧联系表 + 可计算的代理指标（卡点偏差等）。
"""
import json
import re
import subprocess
from pathlib import Path

from .engine import load_project, timeline, resolve
from .probe import probe, require_tools


def _ffmpeg_filter_report(path, vf=None, af=None):
    cmd = ["ffmpeg", "-v", "info", "-i", str(path)]
    if vf:
        cmd += ["-vf", vf]
    if af:
        cmd += ["-af", af]
    cmd += ["-f", "null", "-"]
    p = subprocess.run(cmd, capture_output=True, text=True)
    return p.stderr or ""


def _parse_blackdetect(text):
    out = []
    for m in re.finditer(r"black_start:([\d.]+) black_end:([\d.]+) black_duration:([\d.]+)", text):
        out.append({"start": float(m.group(1)), "end": float(m.group(2)),
                    "duration": float(m.group(3))})
    return out


def _parse_silence(text):
    starts = [float(x) for x in re.findall(r"silence_start:\s*([\d.]+)", text)]
    ends = [(float(a), float(b)) for a, b in
            re.findall(r"silence_end:\s*([\d.]+)\s*\|\s*silence_duration:\s*([\d.]+)", text)]
    out = []
    for i, (end, dur) in enumerate(ends):
        out.append({"start": starts[i] if i < len(starts) else round(end - dur, 3),
                    "end": end, "duration": dur})
    return out


def _parse_freeze(text):
    starts = [float(x) for x in re.findall(r"freeze_start:\s*([\d.]+)", text)]
    durs = [float(x) for x in re.findall(r"freeze_duration:\s*([\d.]+)", text)]
    return [{"start": s, "duration": durs[i] if i < len(durs) else None}
            for i, s in enumerate(starts)]


def _parse_volume(text):
    mean = re.search(r"mean_volume:\s*(-?[\d.]+) dB", text)
    mx = re.search(r"max_volume:\s*(-?[\d.]+) dB", text)
    return {"mean_db": float(mean.group(1)) if mean else None,
            "max_db": float(mx.group(1)) if mx else None}


def gate3_technical(project_dir, proj, shots, video_path, log):
    issues, warnings = [], []
    info = probe(video_path)
    v = info["video"] or {}
    if (v.get("width"), v.get("height")) != (proj.width, proj.height):
        issues.append(f"分辨率 {v.get('width')}x{v.get('height')} != 目标 {proj.width}x{proj.height}")
    if abs((v.get("fps") or 0) - proj.fps) > 1:
        warnings.append(f"帧率 {v.get('fps')} != 目标 {proj.fps}")
    if v.get("codec") != "h264":
        warnings.append(f"视频编码 {v.get('codec')} 非 h264")
    if not info["audio"]:
        issues.append("成片无音轨")
    rows, expected = timeline(shots)
    dur_diff = round(info["duration"] - expected, 3)
    if abs(dur_diff) > 0.6:
        warnings.append(f"成片时长{info['duration']:.2f}s 与分镜预计{expected}s 差{dur_diff}s")

    black = _parse_blackdetect(_ffmpeg_filter_report(
        video_path, vf="blackdetect=d=0.5:pix_th=0.10"))
    # 首尾 0.6s 内的黑帧多为转场/片头片尾，降为警告
    real_black = [b for b in black if b["start"] > 0.6 and b["end"] < info["duration"] - 0.6]
    if real_black:
        issues.append(f"黑帧段 {len(real_black)} 处: {real_black[:5]}")
    elif black:
        warnings.append(f"首尾黑帧 {len(black)} 处（疑似转场）: {black[:3]}")

    silence, volume, freeze = [], {}, []
    if info["audio"]:
        silence = _parse_silence(_ffmpeg_filter_report(
            video_path, af="silencedetect=noise=-50dB:d=1.0"))
        long_silence = [s for s in silence if s["duration"] >= 2.0]
        if long_silence:
            warnings.append(f"异常静音(>=2s) {len(long_silence)} 处: {long_silence[:5]}")
        volume = _parse_volume(_ffmpeg_filter_report(video_path, af="volumedetect"))
        if volume.get("max_db") is not None and volume["max_db"] > -0.3:
            issues.append(f"音频峰值 {volume['max_db']}dB 接近/达到削波")
        if volume.get("mean_db") is not None and volume["mean_db"] < -35:
            warnings.append(f"音频平均电平过低 {volume['mean_db']}dB")
    freeze = _parse_freeze(_ffmpeg_filter_report(
        video_path, af=None, vf="freezedetect=n=-60dB:d=2"))
    if freeze:
        warnings.append(f"疑似重复/冻结帧段 {len(freeze)} 处: {freeze[:5]}（静态镜头可能误报，需人工确认）")

    log(f"关卡3 技术质检: {'通过' if not issues else '不通过'} "
        f"(问题{len(issues)} 警告{len(warnings)}) 黑帧{len(black)} 静音段{len(silence)} 冻结段{len(freeze)}")
    return {"gate": 3, "name": "成片技术质量", "passed": not issues,
            "issues": issues, "warnings": warnings,
            "probe": info, "expected_duration": expected,
            "duration_diff": dur_diff, "black_segments": black,
            "silence_segments": silence, "freeze_segments": freeze,
            "volume": volume, "method": "FFmpeg blackdetect/silencedetect/freezedetect/volumedetect + ffprobe 实测"}


def contact_sheet(project_dir, proj, shots, video_path, log):
    """每镜中点抽一帧拼联系表，供人工/AI 视觉审核。"""
    work = project_dir / proj.work_dir_name
    frames_dir = work / "qc_frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    rows, _ = timeline(shots)
    frame_files = []
    for r in rows:
        mid = (r["out_start"] + r["out_end"]) / 2
        f = frames_dir / f"frame_{r['shot_id']}.jpg"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{mid:.3f}",
                        "-i", str(video_path), "-frames:v", "1",
                        "-vf", "scale=240:-2", str(f)],
                       capture_output=True, text=True)
        if f.exists():
            frame_files.append(f)
    sheet = work / "联系表.jpg"
    if frame_files:
        cols = min(5, len(frame_files))
        rows_n = (len(frame_files) + cols - 1) // cols
        inputs = []
        for f in frame_files:
            inputs += ["-i", str(f)]
        # xstack 拼图
        layout = "|".join(f"{(i % cols) * 240}_{(i // cols) * 427}"
                           for i in range(len(frame_files)))
        # 帧高不一时先统一 pad
        fc = ";".join(f"[{i}:v]pad=240:427:(ow-iw)/2:(oh-ih)/2[p{i}]"
                      for i in range(len(frame_files)))
        fc += ";" + "".join(f"[p{i}]" for i in range(len(frame_files))) + \
              f"xstack=inputs={len(frame_files)}:layout={layout}[out]"
        p = subprocess.run(["ffmpeg", "-y", "-v", "error", *inputs,
                            "-filter_complex", fc, "-map", "[out]",
                            "-frames:v", "1", str(sheet)],
                           capture_output=True, text=True)
        if p.returncode != 0:
            log(f"联系表拼接失败: {(p.stderr or '')[-300:]}")
            return None, [str(f) for f in frame_files]
        log(f"抽帧联系表: {sheet}（{len(frame_files)}镜）")
    return (str(sheet) if sheet.exists() else None), [str(f) for f in frame_files]


def gate4_content(project_dir, proj, shots, video_path, log):
    rows, total = timeline(shots)
    cuts = [r["out_start"] for r in rows[1:]]
    beat_check = []
    for b in proj.beat_points:
        if cuts:
            nearest = min(cuts, key=lambda c: abs(c - b))
            beat_check.append({"beat": b, "nearest_cut": nearest,
                               "diff_sec": round(abs(nearest - b), 3)})
    sheet, frames = contact_sheet(project_dir, proj, shots, video_path, log)
    manual = [
        {"item": "人物一致性（脸/发型/服装跨镜）", "status": "待人工审核",
         "reason": "技术滤镜无法判断身份一致性，请看联系表逐镜核对"},
        {"item": "剧情连贯性/动作衔接", "status": "待人工审核",
         "reason": "需理解画面语义，自动检测不做判断"},
        {"item": "口型与台词同步", "status": "待人工审核",
         "reason": "本系统不做逐字口型识别，请人工耳验/目验"},
        {"item": "画面异常（手指/肢体/穿帮/水印）", "status": "待人工审核",
         "reason": "请看联系表，必要时逐镜播放确认"},
        {"item": "音乐卡点听感", "status": "待人工审核",
         "reason": "下方仅给出切点与卡点的时间偏差数值，听感需人工确认"},
    ]
    log("关卡4 内容初审: 已生成联系表与卡点偏差，5 项内容判断全部标待人工审核（不虚报通过）")
    return {"gate": 4, "name": "内容质量初审", "passed": None,
            "verdict": "待人工审核",
            "issues": [], "warnings": [],
            "manual_review_items": manual,
            "beat_alignment": beat_check,
            "contact_sheet": sheet, "frames": frames,
            "method": "抽帧联系表 + 切点/卡点时间偏差计算；语义判断不自动下结论"}


def run_qc(project_dir, log, video_path=None):
    require_tools()
    project_dir, proj, shots = load_project(project_dir)
    if video_path is None:
        video_path = project_dir / "output" / proj.output_name
    video_path = Path(video_path)
    if not video_path.exists():
        raise FileNotFoundError(f"成片不存在，先 render: {video_path}")
    from .engine import gate1_materials, gate2_timeline
    g1 = gate1_materials(project_dir, proj, shots, log)
    g2 = gate2_timeline(project_dir, proj, shots, log)
    g3 = gate3_technical(project_dir, proj, shots, video_path, log)
    g4 = gate4_content(project_dir, proj, shots, video_path, log)
    report = {"project": proj.name, "video": str(video_path),
              "gates": [g1, g2, g3, g4],
              "technical_passed": g1["passed"] and g2["passed"] and g3["passed"],
              "content_verdict": "待人工审核"}
    out_dir = project_dir / "output"
    out_dir.mkdir(exist_ok=True)
    (out_dir / "质检报告.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_qc_md(report, out_dir / "质检报告.md")
    log(f"质检报告: {out_dir / '质检报告.md'} 技术关卡{'全过' if report['technical_passed'] else '有问题'}，内容关卡待人工审核")
    return report


def _write_qc_md(report, path):
    lines = [f"# 质检报告 — {report['project']}", "",
             f"- 成片: {report['video']}",
             f"- 技术关卡(1-3): {'全部通过' if report['technical_passed'] else '存在问题，见下'}",
             f"- 内容关卡(4): 待人工审核（自动系统不虚报通过）", ""]
    for g in report["gates"]:
        status = {True: "✅ 通过", False: "❌ 不通过", None: "⏳ 待人工审核"}[g["passed"]]
        lines += [f"## 关卡{g['gate']} {g['name']} — {status}", ""]
        if g.get("method"):
            lines.append(f"- 检测方法: {g['method']}")
        for i in g.get("issues", []):
            lines.append(f"- ❌ {i}")
        for w in g.get("warnings", []):
            lines.append(f"- ⚠️ {w}")
        if g["gate"] == 3:
            v = g["probe"].get("video") or {}
            lines.append(f"- 成片参数: {v.get('width')}x{v.get('height')} "
                         f"{v.get('fps')}fps {v.get('codec')} "
                         f"时长{g['probe']['duration']:.2f}s（预计{g['expected_duration']}s）")
            lines.append(f"- 音量: 平均{g['volume'].get('mean_db')}dB 峰值{g['volume'].get('max_db')}dB")
            lines.append(f"- 黑帧段: {len(g['black_segments'])}，静音段: {len(g['silence_segments'])}，"
                         f"冻结段: {len(g['freeze_segments'])}")
        if g["gate"] == 4:
            if g.get("contact_sheet"):
                lines.append(f"- 抽帧联系表: {g['contact_sheet']}")
            for b in g.get("beat_alignment", []):
                lines.append(f"- 卡点{b['beat']}s 最近切点{b['nearest_cut']}s 偏差{b['diff_sec']}s")
            for m in g["manual_review_items"]:
                lines.append(f"- ⏳ {m['item']}: {m['status']}（{m['reason']}）")
        lines.append("")
    Path(path).write_text("\n".join(lines), encoding="utf-8")
