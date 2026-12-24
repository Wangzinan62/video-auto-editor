# Video Auto Editor（自动化视频剪辑系统）

分镜表驱动的自动化剪辑：给一张分镜任务表（CSV/JSON）和一文件夹镜头素材，
自动拼出成片——裁剪、转场、字幕、BGM/音效混音、响度统一、音乐卡点、
四道关卡质检报告，无人值守、断点续跑。

纯 Python 标准库（零第三方依赖）+ FFmpeg，Windows / Linux / macOS 均可。
有独显自动用 NVENC，无独显回退 libx264。默认 9:16、720x1280、60fps，
全部参数可在 project.json 自定义。原始素材只读引用，永不覆盖/删除；
未变化的镜头自动跳过，换一镜只重渲一镜；剧本/台词/分镜顺序绝不擅改。

## 安装

1. Python 3.10+（Windows 安装时勾选 Add to PATH）
2. FFmpeg：Windows 执行 `winget install Gyan.FFmpeg`；Linux
   `sudo apt install ffmpeg`；macOS `brew install ffmpeg`
3. 本仓库克隆/解压到任意目录即可，无需 pip install 任何包。

## 用法

图形界面：双击 `start-gui.bat`（Windows）或 `./start.sh`。

```bash
python vae.py init    ./my-project --name my-project
python vae.py check   ./my-project     # 关卡1+2 检查
python vae.py render  ./my-project     # 自动剪辑出片（断点续跑）
python vae.py qc      ./my-project     # 四道关卡质检
python vae.py replace ./my-project 03 assets/03-v2.mp4   # 换镜重合成
python vae.py export  ./my-project --dest ./exports      # 剪辑+质检+导出
python vae.py watch   ./inbox          # 监听任务文件自动执行
```

项目格式与交接标准见 `docs/project-format.md`，模板在 `templates/`，
示例项目在 `examples/test-project/`（镜头素材请自备）。
功能清单与已知限制见英文 README。

## 测试

```bash
python -m unittest discover -s tests -v
```

## 许可

MIT，见 [LICENSE](LICENSE)。
