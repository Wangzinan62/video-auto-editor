# -*- coding: utf-8 -*-
"""命令行接口：init/check/render/qc/replace/export/watch/gui。
方便共享工作台/定时任务自动触发。退出码 0=成功，1=关卡不通过/失败。
加 --json 时最后一行输出机器可读 JSON 摘要。
"""
import argparse
import json
import shutil
import sys
import time
from pathlib import Path

from .engine import Logger, check, render, replace_shot, init_project
from .qc import run_qc


def _logger(project_dir=None):
    log_file = None
    if project_dir:
        log_file = Path(project_dir) / "logs" / f"run-{time.strftime('%Y%m%d-%H%M%S')}.log"
    return Logger(log_file=log_file)


def _emit(args, payload):
    if getattr(args, "json", False):
        print("RESULT_JSON: " + json.dumps(payload, ensure_ascii=False))


def cmd_init(args):
    log = Logger()
    init_project(args.project, name=args.name, log=log)
    _emit(args, {"ok": True, "project": str(Path(args.project).resolve())})
    return 0


def cmd_check(args):
    log = _logger(args.project)
    result = check(args.project, log)
    for g in result["gates"]:
        for i in g["issues"]:
            log(f"  ❌ {i}")
        for w in g["warnings"]:
            log(f"  ⚠️ {w}")
    _emit(args, {"ok": result["passed"], "passed": result["passed"]})
    return 0 if result["passed"] else 1


def cmd_render(args):
    log = _logger(args.project)
    r = render(args.project, log, force=args.force)
    _emit(args, {"ok": True, "output": r["output"],
                 "duration": r["probe"]["duration"],
                 "size": r["probe"]["size"]})
    return 0


def cmd_qc(args):
    log = _logger(args.project)
    report = run_qc(args.project, log, video_path=args.video)
    _emit(args, {"ok": report["technical_passed"],
                 "technical_passed": report["technical_passed"],
                 "content_verdict": report["content_verdict"]})
    return 0 if report["technical_passed"] else 1


def cmd_replace(args):
    log = _logger(args.project)
    r = replace_shot(args.project, args.shot, args.file, log,
                     new_start=args.start, new_end=args.end)
    _emit(args, {"ok": True, "output": r["output"],
                 "records": r["records"]})
    return 0


def cmd_export(args):
    """render + qc + 拷贝成片与报告到导出目录。"""
    log = _logger(args.project)
    r = render(args.project, log, force=args.force)
    report = run_qc(args.project, log)
    dest = Path(args.dest) if args.dest else Path(args.project) / "export"
    dest.mkdir(parents=True, exist_ok=True)
    copied = []
    for src in [Path(r["output"]),
                Path(args.project) / "output" / "质检报告.md",
                Path(args.project) / "output" / "质检报告.json",
                Path(args.project) / "output" / "剪辑记录.md",
                Path(args.project) / "output" / "剪辑记录.json"]:
        if src.exists():
            shutil.copy2(src, dest / src.name)
            copied.append(str(dest / src.name))
    log(f"导出完成: {dest} 共{len(copied)}个文件")
    _emit(args, {"ok": report["technical_passed"], "export_dir": str(dest),
                 "files": copied, "output": r["output"]})
    return 0 if report["technical_passed"] else 1


def cmd_watch(args):
    """阶段3 共享工作台接入：监听 inbox 目录的任务文件自动执行。
    任务文件 *.task.json: {"project": "项目目录", "action": "render|qc|export|check"}
    处理完移入 done/ 或 failed/，并写 *.result.json。--once 只扫一轮。"""
    inbox = Path(args.inbox)
    inbox.mkdir(parents=True, exist_ok=True)
    (inbox / "done").mkdir(exist_ok=True)
    (inbox / "failed").mkdir(exist_ok=True)
    log = Logger(log_file=inbox / "watch.log")
    log(f"监听任务目录: {inbox}（把 *.task.json 放进来自动执行）")
    while True:
        tasks = sorted(inbox.glob("*.task.json"))
        for t in tasks:
            try:
                spec = json.loads(t.read_text(encoding="utf-8-sig"))
                action = spec.get("action", "export")
                project = spec["project"]
                log(f"执行任务 {t.name}: action={action} project={project}")
                sub = argparse.Namespace(project=project, force=False,
                                         video=None, dest=spec.get("dest"),
                                         json=False)
                fn = {"check": cmd_check, "render": cmd_render,
                      "qc": cmd_qc, "export": cmd_export}[action]
                code = fn(sub)
                result = {"task": t.name, "action": action, "exit_code": code,
                          "finished_at": time.strftime("%Y-%m-%d %H:%M:%S")}
                dest_dir = inbox / ("done" if code == 0 else "failed")
            except Exception as e:
                result = {"task": t.name, "error": str(e),
                          "finished_at": time.strftime("%Y-%m-%d %H:%M:%S")}
                dest_dir = inbox / "failed"
                log(f"任务失败 {t.name}: {e}")
            (dest_dir / (t.stem + ".result.json")).write_text(
                json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            shutil.move(str(t), dest_dir / t.name)
            log(f"任务归档: {dest_dir.name}/{t.name}")
        if args.once:
            log("watch --once 扫描完成")
            return 0
        time.sleep(args.interval)


def cmd_gui(args):
    from .gui import main as gui_main
    gui_main(args.project)
    return 0


def build_parser():
    p = argparse.ArgumentParser(prog="vae", description="自动化视频剪辑系统 V1.0")
    p.add_argument("--json", action="store_true", help="输出机器可读 JSON 摘要")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("init", help="初始化标准项目目录")
    s.add_argument("project"); s.add_argument("--name", default="未命名项目")
    s.set_defaults(fn=cmd_init)

    s = sub.add_parser("check", help="关卡1+2 检查（素材/时间轴）")
    s.add_argument("project"); s.set_defaults(fn=cmd_check)

    s = sub.add_parser("render", help="自动剪辑出片（断点续跑）")
    s.add_argument("project"); s.add_argument("--force", action="store_true",
                                              help="强制重渲所有镜头")
    s.set_defaults(fn=cmd_render)

    s = sub.add_parser("qc", help="四道关卡质检")
    s.add_argument("project"); s.add_argument("--video", default=None)
    s.set_defaults(fn=cmd_qc)

    s = sub.add_parser("replace", help="替换指定镜头并重合成")
    s.add_argument("project"); s.add_argument("shot"); s.add_argument("file")
    s.add_argument("--start", type=float, default=None)
    s.add_argument("--end", type=float, default=None)
    s.set_defaults(fn=cmd_replace)

    s = sub.add_parser("export", help="剪辑+质检+导出成片与报告")
    s.add_argument("project"); s.add_argument("--dest", default=None)
    s.add_argument("--force", action="store_true")
    s.set_defaults(fn=cmd_export)

    s = sub.add_parser("watch", help="监听任务目录（共享工作台接入）")
    s.add_argument("inbox"); s.add_argument("--once", action="store_true")
    s.add_argument("--interval", type=float, default=5.0)
    s.set_defaults(fn=cmd_watch)

    s = sub.add_parser("gui", help="打开中文可视化界面")
    s.add_argument("project", nargs="?", default=None)
    s.set_defaults(fn=cmd_gui)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except Exception as e:
        print(f"错误: {e}", file=sys.stderr)
        if getattr(args, "json", False):
            print("RESULT_JSON: " + json.dumps(
                {"ok": False, "error": str(e)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
