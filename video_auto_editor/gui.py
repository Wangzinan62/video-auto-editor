# -*- coding: utf-8 -*-
"""中文可视化界面（Tkinter 标准库，免安装依赖，Win10 直接跑）。

包含：导入项目/素材/分镜表/字幕音频、自动剪辑、自动质检、镜头替换、
导出成片、任务进度与错误日志。耗时操作在后台线程跑，界面不卡死。
"""
import threading
from pathlib import Path

try:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
except ImportError:  # 无图形环境时仅导入失败，CLI 不受影响
    tk = None

from .engine import Logger, check, render, replace_shot, init_project, load_project
from .qc import run_qc


class App:
    def __init__(self, root, project_dir=None):
        self.root = root
        root.title("自动化视频剪辑系统 V1.0")
        root.geometry("920x640")
        self.project_dir = tk.StringVar(value=project_dir or "")
        self.storyboard = tk.StringVar()
        self.subtitle = tk.StringVar()
        self.bgm = tk.StringVar()
        self.status = tk.StringVar(value="就绪")
        self._build()
        if project_dir:
            self.refresh_shots()

    # ---------- 界面搭建 ----------
    def _build(self):
        pad = {"padx": 6, "pady": 4}
        top = ttk.LabelFrame(self.root, text="项目导入")
        top.pack(fill="x", **pad)
        self._row(top, 0, "项目目录", self.project_dir, self.pick_project,
                  "选择…", extra=("新建项目", self.new_project))
        self._row(top, 1, "分镜任务表", self.storyboard, self.pick_storyboard, "选择…")
        self._row(top, 2, "字幕文件(SRT)", self.subtitle, self.pick_subtitle, "选择…")
        self._row(top, 3, "背景音乐", self.bgm, self.pick_bgm, "选择…")

        mid = ttk.Frame(self.root)
        mid.pack(fill="both", expand=True, **pad)
        left = ttk.LabelFrame(mid, text="镜头列表（分镜表）")
        left.pack(side="left", fill="both", expand=True)
        cols = ("镜号", "顺序", "素材", "时长s", "转场")
        self.tree = ttk.Treeview(left, columns=cols, show="headings", height=12)
        for c in cols:
            self.tree.heading(c, text=c)
            self.tree.column(c, width=90 if c != "素材" else 220)
        self.tree.pack(fill="both", expand=True)
        ttk.Button(left, text="刷新镜头列表", command=self.refresh_shots).pack(**pad)

        right = ttk.LabelFrame(mid, text="操作")
        right.pack(side="right", fill="y", padx=6)
        for text, fn in [("① 检查素材与时间轴（关卡1+2）", self.do_check),
                         ("② 自动剪辑", self.do_render),
                         ("③ 自动质检（四道关卡）", self.do_qc),
                         ("④ 替换选中镜头…", self.do_replace),
                         ("⑤ 导出成片+报告", self.do_export)]:
            ttk.Button(right, text=text, command=fn, width=30).pack(**pad)
        ttk.Label(right, text="说明：原始素材只读引用，\n不会被覆盖或删除；\n未变化的镜头自动跳过\n（断点续跑）。",
                  justify="left").pack(**pad)

        bottom = ttk.LabelFrame(self.root, text="任务进度与日志")
        bottom.pack(fill="both", expand=True, **pad)
        self.progress = ttk.Progressbar(bottom, mode="determinate", maximum=100)
        self.progress.pack(fill="x", **pad)
        ttk.Label(bottom, textvariable=self.status).pack(anchor="w", padx=6)
        self.log_text = tk.Text(bottom, height=10, wrap="word")
        self.log_text.pack(fill="both", expand=True, **pad)

    def _row(self, parent, r, label, var, cmd, btn, extra=None):
        ttk.Label(parent, text=label, width=14).grid(row=r, column=0, sticky="e", padx=4, pady=3)
        ttk.Entry(parent, textvariable=var).grid(row=r, column=1, sticky="ew", padx=4)
        ttk.Button(parent, text=btn, command=cmd).grid(row=r, column=2, padx=4)
        if extra:
            ttk.Button(parent, text=extra[0], command=extra[1]).grid(row=r, column=3, padx=4)
        parent.columnconfigure(1, weight=1)

    # ---------- 日志/进度（线程安全回主线程） ----------
    def log(self, msg):
        self.root.after(0, lambda: (self.log_text.insert("end", msg + "\n"),
                                    self.log_text.see("end")))

    def set_progress(self, done, total, label):
        pct = int(done * 100 / total) if total else 0
        self.root.after(0, lambda: (self.progress.configure(value=pct),
                                    self.status.set(label)))

    def run_async(self, title, fn):
        def worker():
            logger = Logger(echo=self.log)
            try:
                self.root.after(0, lambda: self.status.set(title + " 进行中…"))
                result = fn(logger)
                self.root.after(0, lambda: self.status.set(title + " 完成"))
                return result
            except Exception as e:
                self.log(f"❌ {title}失败: {e}")
                self.root.after(0, lambda: (self.status.set(title + " 失败"),
                                            messagebox.showerror(title, str(e))))
        threading.Thread(target=worker, daemon=True).start()

    # ---------- 文件选择 ----------
    def pick_project(self):
        d = filedialog.askdirectory(title="选择项目目录")
        if d:
            self.project_dir.set(d)
            self.refresh_shots()

    def new_project(self):
        d = filedialog.askdirectory(title="选择新建项目的位置")
        if d:
            init_project(d, log=self.log)
            self.project_dir.set(d)
            self.refresh_shots()

    def pick_storyboard(self):
        f = filedialog.askopenfilename(title="选择分镜任务表",
                                       filetypes=[("分镜表", "*.csv *.json")])
        if f:
            self.storyboard.set(f)
            self._patch_project({"storyboard": f})
            self.refresh_shots()

    def pick_subtitle(self):
        f = filedialog.askopenfilename(title="选择字幕 SRT",
                                       filetypes=[("字幕", "*.srt")])
        if f:
            self.subtitle.set(f)
            self._patch_project({"subtitle_file": f})

    def pick_bgm(self):
        f = filedialog.askopenfilename(title="选择背景音乐",
                                       filetypes=[("音频", "*.mp3 *.wav *.m4a *.aac")])
        if f:
            self.bgm.set(f)
            self._patch_project({"bgm_file": f})

    def _patch_project(self, changes):
        """把界面选择写回 project.json（路径尽量存相对）。"""
        if not self.project_dir.get():
            messagebox.showwarning("提示", "请先选择项目目录")
            return
        from .models import Project
        pdir = Path(self.project_dir.get())
        proj = Project.load(pdir)
        for k, v in changes.items():
            try:
                v = str(Path(v).resolve().relative_to(pdir.resolve()))
            except Exception:
                pass
            setattr(proj, k, v)
        proj.save(pdir)
        self.log(f"已更新项目配置: {changes}")

    # ---------- 操作 ----------
    def _require_project(self):
        if not self.project_dir.get():
            messagebox.showwarning("提示", "请先导入项目目录")
            return False
        return True

    def refresh_shots(self):
        if not self.project_dir.get():
            return
        try:
            _, proj, shots = load_project(self.project_dir.get())
        except Exception as e:
            self.log(f"读取分镜表失败: {e}")
            return
        for item in self.tree.get_children():
            self.tree.delete(item)
        for s in shots:
            self.tree.insert("", "end", iid=s.shot_id,
                             values=(s.shot_id, s.order, s.file,
                                     round(s.dur or 0, 2), s.transition))
        self.storyboard.set(proj.storyboard)
        self.subtitle.set(proj.subtitle_file)
        self.bgm.set(proj.bgm_file)
        self.log(f"项目《{proj.name}》共 {len(shots)} 镜，"
                 f"{proj.width}x{proj.height} {proj.fps}fps")

    def do_check(self):
        if self._require_project():
            self.run_async("检查", lambda log: check(self.project_dir.get(), log))

    def do_render(self):
        if self._require_project():
            self.run_async("自动剪辑",
                           lambda log: render(self.project_dir.get(), log,
                                              progress=self.set_progress))

    def do_qc(self):
        if self._require_project():
            self.run_async("自动质检",
                           lambda log: run_qc(self.project_dir.get(), log))

    def do_replace(self):
        if not self._require_project():
            return
        sel = self.tree.selection()
        if not sel:
            messagebox.showwarning("提示", "请先在镜头列表选中要替换的镜头")
            return
        shot_id = sel[0]
        f = filedialog.askopenfilename(title=f"选择镜{shot_id}的新素材",
                                       filetypes=[("视频", "*.mp4 *.mov *.mkv *.webm")])
        if f:
            self.run_async(f"替换镜{shot_id}",
                           lambda log: replace_shot(self.project_dir.get(),
                                                    shot_id, f, log))

    def do_export(self):
        if not self._require_project():
            return
        dest = filedialog.askdirectory(title="选择导出目录")
        if not dest:
            return
        import argparse
        from .cli import cmd_export

        def job(log):
            args = argparse.Namespace(project=self.project_dir.get(),
                                      dest=dest, force=False, json=False)
            return cmd_export(args)
        self.run_async("导出", job)


def main(project_dir=None):
    if tk is None:
        raise RuntimeError("当前环境无 Tkinter 图形界面，请使用 CLI 子命令")
    root = tk.Tk()
    App(root, project_dir)
    root.mainloop()


if __name__ == "__main__":
    main()
