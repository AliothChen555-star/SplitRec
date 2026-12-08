# SplitRec · 分区录屏

> **一次框选多个区块，一键开录，结束自动得到多个帧级同步的独立视频文件。**
> Minimal multi-region screen recorder for Windows — drag to select regions across one or more monitors, record once, get one synchronized video per region.

[![CI](https://github.com/AliothChen555-star/SplitRec/actions/workflows/ci.yml/badge.svg)](https://github.com/AliothChen555-star/SplitRec/actions/workflows/ci.yml)
![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-blue)
![Platform Windows](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6)
![License GPL-3.0-or-later](https://img.shields.io/badge/License-GPL--3.0--or--later-green)

---

## 为什么做 SplitRec？

想在同一块（或多块）屏幕上把不同窗口、画面分区同时录成多个独立视频文件时，传统做法是 **OBS + Source Record 插件**，需要建场景、加采集源、逐个配裁剪像素、再逐个挂 Source Record 滤镜和编码器。

SplitRec 把这件事压缩到三步：**① 像截图一样拖出区域 → ② 选 1–5 档画质 → ③ 点红色录制按钮（或按 `F9`）**。

| 环节 | OBS + Source Record | SplitRec |
|---|---|---|
| 划分区域 | 手动添加裁剪滤镜并输入像素坐标 | 全屏定格遮罩像截图一样拖拽框选 + 8 手柄缩放 + 放大镜 + 列表数值微调 |
| 多屏同步 | 逐屏建源、逐路挂滤镜 | 单条 FFmpeg 滤镜图同时采集多块显示器，一并裁剪编码，**帧级同步** |
| 画质配置 | 数十项编码器参数 | 默认 **5 档画质预设**（恒定质量 CRF/CQ），折叠的「高级设置」才展开完整参数 |
| 界面干扰 | 完整导播台界面 | 黑灰白红极简界面，开录自动收起为防录入迷你条，红框只在开录时闪亮 1.5 秒 |

---

## 核心特性

### 1. 截图式多区块框选 & 跨多显示器同时录制
- **像截图一样框选**：进入全屏定格遮罩后，直接拖拽连续拉出多个区域（允许重叠），支持 8 手柄缩放、`Shift` 锁比例、`Alt` 中心缩放、15×15 像素放大镜、常用比例快捷条（`16:9` / `9:16` / `4:3` / `1:1`）和键盘微调。
- **跨屏混合 DPI 精准对齐**：完整适配不同分辨率与混合缩放（如 1080p @ 100% + 2K @ 150%），底层坐标全部以物理像素记录并自动对齐偶数宽高；支持同时在多块显示器上各自划分多个区域，一次录制全部输出。
- **内置分屏模板**：左右二分、上下二分、四宫格、三栏、9:16 竖屏居中、整屏单区域一键应用；区域列表与预览框双向实时联动。

### 2. 5 档傻瓜画质 + 5 标签全面高级设置
- **5 档预设**（省空间 15fps / 流畅 30fps / 标准 30fps / 高清 60fps / 极致 60fps）：全部采用质量恒定模式（CQ/CRF），画面尺寸变化时观感一致，并实时估算 `MB/分钟`。
- **硬件编码自动探测与溢出分配**：启动时通过真实试编码探测可用编码器（`NVENC → QSV → AMF → MediaFoundation → libx264 → libopenh264`）及并发上限；超出消费级显卡并发路数时自动平滑溢出到核显/软编，避免整场录制失败。
- **高级设置（默认折叠）**：
  - **视频编码**：编码器、编码格式（H.264 / HEVC / AV1）、帧率（含自定义）、速度预设、关键帧间隔；
  - **码率控制**：CQ/CRF 质量滑杆（0–51）/ VBR 平均码率（含最大码率上限）/ CBR 固定码率、CFR/VFR 帧率同步；
  - **画面采集**：输出缩放（100% / 75% / 50%）、像素格式（`yuv420p` / `yuv444p`）、采集方式（`ddagrab` / `gfxcapture` / `gdigrab`）、鼠标指针、开录红框闪亮开关、倒计时；
  - **音频**：混音单轨 / 独立多音轨、采样率（48 / 44.1 kHz）、声道、AAC 码率（128–320 kbps）；
  - **输出文件**：MP4 / MKV / MOV 容器、文件名模板、独立子文件夹、磁盘空间保护阈值。

### 3. 双通道音频（系统声音 + 麦克风）
- 主界面独立提供**系统声音（WASAPI 回环）**与**麦克风**两个通道：独立开关、播放/录音设备选择、**0%–200% 音量增益滑杆**、10 格实时跳动电平条，支持一键刷新热插拔设备。
- 系统声音内置主时钟静音补齐，解决 Windows WASAPI 无声时不发包导致的时长缩短和音画漂移。
- 支持**混音单轨**（`amix` + `alimiter` 防爆音，普通播放器开箱即听）和**独立多音轨**（带 `System Audio` / `Microphone` 标签，剪映 / PR / 达芬奇直接分轨调音）。

### 4. 防崩溃与无干扰录制体验
- **先录 MKV，停录秒转 MP4**：录制中写入抗崩溃的 MKV，按下停止后向 FFmpeg 发送 `q` 优雅结束并无损转封装为 `+faststart` MP4，断电/异常退出也不会损坏已录片段。
- **防录入自身**：主窗口、置顶迷你条与闪亮红框均调用 Windows `WDA_EXCLUDEFROMCAPTURE`，不会出现在录像里。
- **红框不常驻**：开录时各区域红框仅闪亮约 1.5 秒后自动淡出，不遮挡工作区；录制中途点击迷你条虚线框图标可随时再闪一次确认边界。

---

## 快速开始

### 环境要求
- **操作系统**：Windows 10 (2004+) 或 Windows 11（64 位）
- **Python**：3.12+（推荐配合 [uv](https://docs.astral.sh/uv/) 运行）
- **FFmpeg**：7.x / 8.x Windows 构建（需含 `ddagrab` 滤镜，如 [BtbN/FFmpeg-Builds](https://github.com/BtbN/FFmpeg-Builds/releases)），放在 `PATH` 中，或通过环境变量 `SPLITREC_FFMPEG` 指定 `ffmpeg.exe` 路径。

### 运行桌面软件

```powershell
git clone https://github.com/AliothChen555-star/SplitRec.git
cd SplitRec
uv run --python 3.12 python -m splitrec
```

如需指定自定义 FFmpeg 路径：

```powershell
$env:SPLITREC_FFMPEG = "C:\path\to\ffmpeg.exe"
uv run --python 3.12 python -m splitrec
```

### 命令行用法（无 UI 录制 / 硬件探测）

```powershell
# 探测本机可用视频编码器与硬编并发上限（输出 JSON）
uv run --python 3.12 python -m splitrec probe

# 按 JSON 布局文件录制 10 秒并自动封装为多个 MP4
uv run --python 3.12 python -m splitrec record --config layout.json --seconds 10
```

---

## 快捷键一览

| 场景 | 快捷键 / 操作 | 说明 |
|---|---|---|
| 全局 | `F9` | 开始 / 停止录制（其他软件在前台时同样有效） |
| 全局 | `Ctrl + Shift + A` | 呼出全屏截图式框选遮罩 |
| 框选遮罩 | 拖拽空白 / 拖框内 / 拖 8 手柄 | 新建区域 / 移动 / 缩放（`Shift` 锁比例，`Alt` 中心缩放） |
| 框选遮罩 | `方向键` / `Shift + 方向键` | 微移 1 物理像素 / 10 物理像素 |
| 框选遮罩 | `Ctrl + 方向键` | 微调选中区域尺寸 |
| 框选遮罩 | `Delete` / 右键点框内 | 删除选中区域 |
| 框选遮罩 | `Enter` / 双击 / `Esc` | 确认保存 / 取消本次改动 |
| 区域列表 | 焦点在数值框时滚轮 / `Shift + 滚轮` | 数值 ±1 / ±10 微调 |

---

## 架构概览

```mermaid
flowchart LR
    UI["ui/ (PySide6)<br/>MainWindow · RegionOverlay<br/>AudioPanel · QualityPanel<br/>MiniBar · BorderFlash"]
    CORE["core/ (纯 Python, 零 Qt 依赖)<br/>models · presets · estimate<br/>encoder_probe · ffmpeg_cmd<br/>templates · config"]
    PLAT["platform/ (跨平台接口)<br/>base.py → win/<br/>monitors · capture_source<br/>loopback · hotkeys · exclude"]
    ENG["engine/<br/>FfmpegEngine · postprocess"]
    FF[["FFmpeg 单进程<br/>多屏 ddagrab → split → crop×N → encode×N"]]
    OUT[("区域1.mp4 / 区域2.mp4 / ...")]

    UI --> CORE
    UI --> PLAT
    CORE --> ENG
    PLAT --> ENG
    ENG --> FF --> OUT
```

```text
SplitRec/
├─ src/splitrec/
│  ├─ core/          # 纯 Python 核心逻辑（物理像素模型、预设、探测、命令构建、配置）
│  ├─ engine/        # FFmpeg 子进程状态机、进度解析、优雅停止、音频混音与 MKV→MP4 封装
│  ├─ platform/      # 跨平台抽象接口（base.py）与 Windows 实现（win/），预留 macOS / Linux
│  └─ ui/            # PySide6 极简黑灰红界面、截图遮罩、双通道音频面板、闪亮红框、迷你条
├─ tests/
│  ├─ unit/          # 核心纯逻辑单测（含核心层零 Qt 依赖 AST 检查）
│  ├─ integration/   # 真实 FFmpeg 多区域/双屏/双音源混音与分轨端到端集成测试
│  └─ ui/            # pytest-qt 离屏交互、窗口防拉伸与混合 DPI 像素采样回归测试
├─ spikes/           # 实机采集验证脚本（s1_ddagrab.ps1）
├─ TASKBOOK.md       # 完整需求、架构与里程碑指导书
└─ DEVLOG.md         # 按提交记录的开发日志（做了什么、怎么做、踩坑与验证）
```

---

## 开发与测试

```powershell
# 代码检查
uv run --no-project --python 3.12 --with ruff ruff check src tests

# 运行全部单元测试 + FFmpeg 集成测试 + pytest-qt 界面测试（当前 107 项）
$env:PYTHONPATH = "src"
$env:QT_QPA_PLATFORM = "offscreen"
uv run --no-project --python 3.12 --with pytest --with pytest-qt --with pyside6 --with platformdirs pytest tests/unit tests/integration tests/ui -v
```

---

## 路线图与相关文档

- **已完成（MVP）**：多屏同步分区录制、截图式多框选、5 档预设 + 5 标签高级设置、系统声音 + 麦克风双通道混音/分轨与实时电平条、混合 DPI 适配、开录红框闪亮、防录入迷你条与全局热键。
- **规划中（M5–M7）**：
  - 录制暂停/继续（分段无损拼接）、悬停自动吸附窗口边缘、整屏同步输出开关、录制中途跟随默认播放设备切换；
  - 锁定发布用稳定版 GPL FFmpeg（`ffmpeg.lock.json`）+ Windows 安装包（Nuitka / PyInstaller + Inno Setup）与便携版发布；
  - macOS（ScreenCaptureKit / VideoToolbox）与 Linux（X11 / Wayland PipeWire）平台适配。
- **相关文档**：
  - [任务指导书（TASKBOOK.md）](TASKBOOK.md)
  - [开发日志（DEVLOG.md）](DEVLOG.md)
  - [第三方组件与许可证声明（THIRD_PARTY_NOTICES.md）](THIRD_PARTY_NOTICES.md)
  - 配套开源 Agent Skill 仓库：[desktop-capture-skills](https://github.com/AliothChen555-star/desktop-capture-skills)（`ffmpeg-screen-capture` & `pyside6-desktop`，MIT）

---

## 许可证与声明

本项目以 **[GNU GPL-3.0-or-later](LICENSE)** 协议开源。第三方依赖及对应许可证见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

> 注：视频/音频编解码格式（H.264 / HEVC / AAC 等）的专利政策因国家或地区而异，与软件著作权许可证相互独立，请按所在地区法律合规使用。
