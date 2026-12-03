# SplitRec 分区录屏 —— 任务指导书

> 版本：v0.2 · 日期：2026-11-27 · 状态：**决策已确认，可进入 M0**
> 项目名：**SplitRec**（已确认） · 技术栈：Python 3.12 + PySide6 + FFmpeg · 开源协议：GPL-3.0-or-later（见 2.6）
> 一句话定位：**一次框选多个区块，一键开录，结束自动得到多个独立视频文件。** 是"OBS + Source Record 插件"的极简替代品。

---

## 0. 本机环境勘察结果（已实测）

| 项目 | 结果 | 对方案的影响 |
|---|---|---|
| 操作系统 | Windows | 首版只做 Windows 10 2004+ / Windows 11 |
| FFmpeg | `F:\ffmpeg-master-latest-win64-gpl-shared`（2026-08 master 构建） | 已带 `ddagrab`（DXGI 桌面复制）、`gfxcapture`（Windows Graphics Capture） |
| 硬件编码器 | `h264/hevc/av1_nvenc`、`*_qsv`、`*_amf`、`*_d3d12va`、`*_mf` | N 卡 / Intel / AMD 三家硬编都能走同一套命令模板 |
| 软件编码器 | `libx264`、`libsvtav1`、`libaom-av1` 等 | 硬编不可用时兜底 |
| Python | 3.12、3.13、Anaconda | 可直接起 Python 项目 |
| .NET SDK | 3.1 / 7 / 8 / 9 | C# 方案也可行（备选） |
| uv | `~/.local/bin/uv.exe` | 用 uv 管理环境与依赖 |
| 编码器实测（`probe_encoders.py`，1080p 真实试编码） | ✅ h264/hevc/av1_nvenc（单进程 **8 路并发**通过）、h264/hevc_qsv、h264_mf、libx264、libx265、libopenh264、libsvtav1；❌ AMF（无 AMD 显卡）、av1_qsv（核显不支持） | 默认链路 NVENC → QSV → x264 |
| 多路输出图实测 | `split → 3×crop → 2×NVENC + 1×x264`：三个文件帧数 **90/90/90 完全一致** | 单采集多输出方案成立 |
| ddagrab 实测 | 在 AI 代理的执行环境里返回 `Desktop duplication access denied`（不是交互式桌面会话）；需要你在自己的终端跑 [spikes/s1_ddagrab.ps1](spikes/s1_ddagrab.ps1) | S1 剩余部分由你本机执行；CI 用 `testsrc2` 代替真实采集 |
| 全局 skill | 已安装 6 个与本项目相关的 skill（见第 9 节） | — |

---

## 1. 产品目标与范围

### 1.1 核心价值
1. **分区同时录制**：同一块屏幕划分 N 个矩形区块（可重叠），共用一次屏幕采集，**帧级同步**，结束时输出 N 个视频文件。
2. **画质傻瓜化**：5 档预设一点即用；"高级"折叠面板才暴露编码细节。
3. **区块像截图一样拖出来**：全屏遮罩 → 拖拽框选 → 拖手柄微调 → 列表里再改数值。

### 1.2 对标与简化

| OBS + Source Record 的做法 | SplitRec 的做法 |
|---|---|
| 建场景 → 加源 → 加裁剪滤镜 → 手填像素 → 每个源配 Source Record 滤镜 → 配编码器 | 点"框选" → 拖出区域 → 点"录制" |
| 编码参数几十项 | 5 档预设 + 1 个"高级"面板 |
| 区域只能输数字 | 拖拽 + 手柄 + 方向键微调 + 数值框，四种方式同步 |

### 1.3 范围划分

**MVP（必须有）**
- 选择显示器；全屏遮罩框选多个区域；拖动/缩放/删除；数值微调。
- 区域列表（编号、名称、X/Y/W/H）。
- 5 档画质预设 + 高级自定义。
- 一键开始/停止；全局快捷键；录制计时。
- 所有区域一次采集、同步编码，输出 N 个 MP4。
- 软件自身窗口不出现在录像中。
- 布局保存（下次打开自动恢复上一次的区域）。
- **系统声音**（WASAPI 回环）：每个输出文件都带同一条音轨，可一键关闭（见 4.8）。

**第二阶段（应该有）**
- 麦克风（与系统声音混音或分轨）。
- 快速分屏模板：左右二分、上下二分、四宫格、三栏、9:16 竖屏居中。
- 额外输出一条"整屏"视频（等同 OBS 主录制）。
- 暂停/继续（分段 + 结束时无损拼接）。
- 单个区域独立画质覆盖。
- 吸附窗口边缘（像 Snipaste 那样鼠标悬停自动识别窗口矩形）。

**不做（明确排除）**
- 直播推流、场景切换、转场、滤镜特效、摄像头画中画、视频剪辑。
- macOS / Linux 的实现（首版不投入，但**从第一天起按 2.5 预留接口**，核心层在三平台 CI 上跑单测）。

---

## 2. 技术选型

### 2.1 关键认识
录屏软件真正吃性能的是 **"采集 + 缩放/裁剪 + 编码"**，这部分无论选什么语言，都应该交给 **FFmpeg / GPU 原生代码** 完成。外壳语言只负责 **UI + 进程编排 + 配置**，对性能几乎没有影响。所以选型的核心是：**UI 开发效率、框选遮罩的实现难度、打包体积、后续可演进性**。

### 2.2 候选方案对比

| 维度 | **A. Python + PySide6(Qt6) + FFmpeg** | B. C++ + Qt6 + libav*/D3D11 | C. C# + WPF/WinUI + FFmpeg | D. Rust + Tauri(Web UI) |
|---|---|---|---|---|
| 开发速度 | ★★★★★ | ★★ | ★★★★ | ★★★ |
| 运行性能（编码链路） | ★★★★（FFmpeg 原生） | ★★★★★（可零拷贝） | ★★★★ | ★★★★ |
| 框选遮罩/自绘 UI | ★★★★★ Qt 自绘极强 | ★★★★★ | ★★★★ | ★★★（透明全屏窗口坑多） |
| 高 DPI / 多显示器 | ★★★★ Qt 处理完善 | ★★★★ | ★★★ | ★★★ |
| 打包体积 | 约 80–120 MB（含 FFmpeg） | 约 40–60 MB | 约 60–100 MB | 约 30–60 MB |
| AI 辅助开发友好度 | ★★★★★ | ★★★ | ★★★★ | ★★★ |
| 后续演进 | UI 代码与 C++ Qt 同构，可平移 | — | 仅 Windows | — |

### 2.3 结论（已确认）：**方案 A —— Python 3.12 + PySide6 + FFmpeg（CLI 子进程）**

理由：
1. **性能不受 Python 拖累**：Python 不碰任何一帧画面，帧数据全在 FFmpeg/GPU 内流转。
2. **一条 FFmpeg 命令就能实现"一次采集 → 多路裁剪 → 多路编码 → 多文件输出"**，天然帧级同步，这正是 Source Record 的核心效果。
3. **Qt 做"截图式框选遮罩"是强项**（无边框置顶透明窗口 + QPainter 自绘 + 手柄交互），黑灰红极简风格用 QSS 很容易统一。
4. 本机 Python + FFmpeg 已就绪，可立即开工。
5. **留有升级通道**：引擎层抽象为 `RecorderEngine` 接口。若后期 FFmpeg CLI 遇到瓶颈（如录制中动态增删区域、极致零拷贝），可以换成 C++ 原生引擎（libobs 或 libav* + D3D11），UI 层不动。



### 2.4 依赖清单（方案 A）

| 用途 | 依赖 |
|---|---|
| UI | `PySide6` |
| 环境/包管理 | `uv`（或 venv + pip） |
| Win32 API（窗口防录、全局热键、DPI） | `ctypes`（标准库，零依赖）；必要时 `pywin32` |
| 系统声音回环（MVP） | `PyAudioWPatch`（MIT，WASAPI loopback）；命名管道用 `pywin32`（PSF 许可） |
| 跨平台路径 | `platformdirs`（配置/默认输出目录） |
| 测试 | `pytest`、`pytest-qt` |
| 代码规范 | `ruff`、`mypy`（可选） |
| 打包 | `PyInstaller`（onedir，先求稳）→ 后期可换 `Nuitka` 提速瘦身 |
| 安装器 | `Inno Setup` |
| 引擎 | FFmpeg 可执行文件随包分发（`resources/ffmpeg/`，构建时按锁文件下载，不进 git） |

### 2.5 跨平台预留（先做 Windows，接口一次定好）

**原则**：平台相关代码只允许出现在 `platform/<os>/`，其余代码只依赖接口；核心层从第一天起在 Windows / macOS / Ubuntu 三平台 CI 上跑单测。

| 接口（`platform/base.py`） | Windows（MVP 实现） | macOS（预留） | Linux（预留） |
|---|---|---|---|
| `ScreenProvider` 显示器枚举 + 映射到采集索引 | Qt `QScreen` + DXGI 输出匹配 | Qt + avfoundation 设备号 | Qt + X11 屏幕 / Wayland 门户 |
| `CaptureSourceBuilder` 生成 FFmpeg 输入参数 | `ddagrab`（备选 `gdigrab`、`gfxcapture`） | `avfoundation`（后续可换 ScreenCaptureKit） | `x11grab`；Wayland 走 PipeWire 门户 |
| `AudioLoopbackSource` 系统声音 | WASAPI 回环（PyAudioWPatch） | ScreenCaptureKit 音频（macOS 13+） | FFmpeg 直接 `-f pulse -i <sink>.monitor` |
| `CaptureExcluder` 自身窗口防录 | `SetWindowDisplayAffinity` | `NSWindow.sharingType = none` | X11 无 → 录制时自动隐藏窗口 |
| `HotkeyService` 全局热键 | `RegisterHotKey` | Carbon 热键（需辅助功能权限） | X11 `XGrabKey` / 门户 GlobalShortcuts |
| `EncoderCandidates` 编码器候选 | NVENC / QSV / AMF / x264 | VideoToolbox / x264 | NVENC / VAAPI / x264 |

额外约束：路径一律 `pathlib` + `platformdirs`；文件名用跨平台安全的清洗规则；FFmpeg 可执行文件按 `sys.platform` 解析；不在核心层出现 `ctypes.windll`。

### 2.6 开源与 FFmpeg 版本选择（已定方案）

**SplitRec 采用 GPL-3.0-or-later 开源。** 理由：
1. 可以**名正言顺地打包 GPL 版 FFmpeg（含 x264）**，软件编码兜底画质最好，不存在许可证争议；
2. 与同类开源录屏软件一致：OBS（GPL-2.0+）、ShareX（GPL-3.0）；
3. 依赖全部兼容：PySide6（LGPL-3）、PyAudioWPatch（MIT）、pywin32（PSF）、PyInstaller 引导程序（GPL + 例外条款）。

**FFmpeg "换版本"**：

| 现在本机 | 发布用 | 原因 |
|---|---|---|
| `master-latest-win64-gpl-shared`（每日快照） | **BtbN 稳定分支的固定版本**，如 `ffmpeg-n8.x-latest-win64-gpl-8.x`（M0 时取当时最新的稳定版并核对 `ddagrab` 等滤镜存在） | 每日快照无法固定、无法复现，也不好对应源码 |

发布时必须做到（列入 M6）：
- `ffmpeg.lock.json` 记录下载地址 + SHA-256，由脚本/CI 下载，**二进制不进 git**；
- 安装包附带 FFmpeg 许可证文本 + `THIRD_PARTY_NOTICES.md`（列出全部第三方组件及许可证）；
- 在同一个 GitHub Release 附上**对应源码**（FFmpeg 源码包 + BtbN 构建配方的提交号），满足 GPL 的源码提供义务；
- 设置里允许"使用我自己的 ffmpeg.exe"（方便发行版打包者和想用 LGPL 版的人）；
- 引擎代码**不硬依赖 x264**：编码器全靠运行时探测，所以 LGPL 版 FFmpeg（无 x264，软件兜底换成 OpenH264/SVT-AV1）也能直接跑；
- README 说明 H.264/HEVC/AAC 的专利问题因地区而异（与著作权许可证是两回事）。

**后续瘦身**（M6 之后）：在 GitHub Actions 里只编译需要的组件（ddagrab/gdigrab、crop/split/scale/aresample、NVENC/QSV/AMF/x264、AAC、MKV/MP4、file/pipe），体积从约 100–200 MB 降到约 20–30 MB。

---

## 3. 总体架构

```mermaid
flowchart LR
    subgraph UI["UI 层 (PySide6)"]
        MW["主窗口"]
        OV["框选遮罩"]
        MB["录制迷你条"]
        ADV["高级设置"]
    end
    subgraph CORE["核心层 (纯 Python, 可单测)"]
        M["数据模型 Region / Profile / Session"]
        P["画质预设映射"]
        PROBE["编码器探测"]
        B["FFmpeg 命令构建器"]
        CFG["配置持久化"]
    end
    subgraph ENGINE["引擎层"]
        R["RecorderEngine 接口"]
        FF["FfmpegEngine 子进程管理"]
        POST["后处理: MKV→MP4 封装"]
    end
    FFMPEG[["ffmpeg.exe: ddagrab → split → crop×N → encode×N"]]
    OUT[("区域1.mp4 / 区域2.mp4 / ...")]

    MW --> M
    OV --> M
    ADV --> P
    M --> B
    P --> B
    PROBE --> P
    B --> R --> FF --> FFMPEG --> POST --> OUT
    CFG <--> M
```

### 3.1 录制链路（Plan A：单采集多输出，保证同步）

```
ddagrab(显示器 N, fps) ──GPU帧──> hwdownload,format=bgra ──> split=N
    ├─ crop=w1:h1:x1:y1 → format=nv12 → 编码器 → 区域1.mkv
    ├─ crop=w2:h2:x2:y2 → format=nv12 → 编码器 → 区域2.mkv
    └─ ...
停止 → 向 stdin 写 "q" 优雅结束 → 各 MKV 无损封装为 MP4
```

示例命令（2 个区域，NVENC，画质 3 档）：

```bash
ffmpeg -hide_banner -y ^
  -filter_complex "ddagrab=output_idx=0:framerate=30:draw_mouse=1,hwdownload,format=bgra,split=2[s1][s2];[s1]crop=960:1080:0:0,format=nv12[o1];[s2]crop=960:1080:960:0,format=nv12[o2]" ^
  -map "[o1]" -c:v h264_nvenc -preset p5 -rc vbr -cq 24 -b:v 0 -g 60 -fps_mode cfr "2026-11-25_21-30-05_区域1.mkv" ^
  -map "[o2]" -c:v h264_nvenc -preset p5 -rc vbr -cq 24 -b:v 0 -g 60 -fps_mode cfr "2026-11-25_21-30-05_区域2.mkv"
```

**为什么先录 MKV 再转 MP4**：MKV 在程序崩溃/断电时仍可播放；停止后 `-c copy -movflags +faststart` 转封装成 MP4，秒级完成、不损画质。

### 3.2 Plan B（性能备选，需 Spike 验证）
每个区域各开一个 `ddagrab`（用其 `offset_x/offset_y/video_size` 在 GPU 上裁剪），帧不回传 CPU，直接送 NVENC/QSV/AMF。优点是 4K@60 多区域时显著省 CPU 与内存带宽；风险是 DXGI 桌面复制对同一输出的多实例限制、多实例间时间戳对齐。**由 Spike S6 的基准测试决定是否启用。**

### 3.3 录制状态机

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Preparing: 点击录制/热键
    Preparing --> Recording: ffmpeg 首帧输出
    Preparing --> Error: 启动失败/编码器不可用
    Recording --> Stopping: 点击停止/热键
    Recording --> Error: 进程异常退出
    Stopping --> Finalizing: ffmpeg 正常退出
    Finalizing --> Idle: MP4 封装完成, 弹出"打开文件夹"
    Error --> Idle: 提示原因 + 已保存的片段仍保留
```

---

## 4. 功能需求明细

### 4.1 区域（Region）模型

```python
@dataclass
class Region:
    id: str            # uuid
    index: int         # 显示编号 1..N
    name: str          # 默认 "区域1"，可改，用于文件名
    x: int; y: int     # 物理像素，相对所选显示器左上角
    w: int; h: int     # 物理像素，强制偶数
    enabled: bool = True
    quality_override: Profile | None = None   # 第二阶段
```

规则：
- **坐标一律存物理像素**；UI 显示与交互时再按 `devicePixelRatio` 换算（高 DPI 的头号坑）。
- 宽高自动对齐为**偶数**（yuv420 编码硬性要求），最小 `128×128`（可配置）。
- 区域超出屏幕时自动裁回屏幕内；**允许区域重叠**。
- 软上限 8 个区域（受硬件编码器并发路数限制，见 7.2）。

### 4.2 框选遮罩（截图式交互）

进入方式：主窗口"＋ 框选区域"按钮 / 快捷键 `Ctrl+Shift+A`。

| 交互 | 行为 |
|---|---|
| 进入 | 所选显示器上覆盖一层**定格截图 + 40% 黑色遮罩**，十字光标 |
| 拖拽空白处 | 拉出新矩形，矩形内恢复原亮度；左上角实时显示 `W × H`，右下角显示 `X, Y` |
| 拖拽 8 个手柄 | 缩放；按住 `Shift` 锁定比例；按住 `Alt` 以中心缩放 |
| 拖拽矩形内部 | 移动 |
| 方向键 | 微移 1 px；`Shift+方向键` 10 px；`Ctrl+方向键` 调整尺寸 |
| 鼠标附近 | 放大镜（显示像素网格 + 坐标 + 颜色），方便精确对齐 |
| 比例快捷 | 浮动工具条：`自由 / 16:9 / 9:16 / 4:3 / 1:1`、`输入精确数值` |
| 连续框选 | 一次进入可连续画多个；已画的区域显示白色虚线框 + 编号徽标 |
| 右键 / `Delete` | 删除当前选中区域 |
| `Enter` / 双击 / 工具条"✓" | 确认并返回主窗口 |
| `Esc` | 取消本次所有改动 |
| 吸附（第二阶段） | 悬停时自动高亮鼠标下的窗口/控件矩形，单击即选中 |

### 4.3 数值微调（主窗口区域列表）
- 每行：`编号徽标 | 名称(可编辑) | X | Y | W | H | 👁 启用 | ⋯ 更多 | ✕`。
- 数值框支持鼠标滚轮 ±1、`Shift+滚轮` ±10、拖拽数值标签改值。
- 修改数值时，顶部缩略图里的对应框**实时联动**；选中列表行 = 缩略图里该框高亮。
- "⋯"菜单：复制区域、居中、填满宽/高、设为 16:9 / 9:16、单独画质（第二阶段）。

### 4.4 画质：5 档预设

**原则**：用"质量恒定"（CRF/CQ）而不是固定码率，这样无论区域大小，每档的观感一致；码率会随区域面积自动伸缩。

| 档位 | 名称 | 帧率 | x264 (CRF / preset) | NVENC (CQ / preset) | QSV (ICQ) | AMF (QP) | 适用场景 |
|---|---|---|---|---|---|---|---|
| 1 | 省空间 | 15 | 30 / veryfast | 32 / p3 | 32 | 32 | 长时间挂机、文档/PPT 演示 |
| 2 | 流畅 | 30 | 26 / veryfast | 28 / p4 | 28 | 28 | 网课、会议、日常教程 |
| **3** | **标准（默认）** | 30 | 23 / faster | 24 / p5 | 24 | 24 | 通用 |
| 4 | 高清 | 60 | 20 / fast | 21 / p6 | 21 | 21 | 游戏、动画、快速滚动内容 |
| 5 | 极致 | 60 | 16 / medium | 17 / p7 | 17 | 17 | 后期剪辑素材 |

通用参数：H.264、`yuv420p`、关键帧间隔 2 秒、`-fps_mode cfr`、绘制鼠标。
UI 上每档下方显示一行灰字：`标准 · 30fps · 约 X MB/分钟（按当前区域估算）`。估算值由"每像素比特经验表 × 总像素 × 帧率"得出，标注"约"。

**编码器自动选择**（启动时探测，结果缓存）：`NVENC → QSV → AMF → x264`。探测方法：对每个候选编码器用 `-f lavfi -i color=size=256x256 -frames:v 5 -f null -` 做真实试编码，而不是只看 `-encoders` 列表。

### 4.5 高级自定义（默认折叠，分组展示）

| 分组 | 选项 |
|---|---|
| 视频编码 | 编码器（自动/NVENC/QSV/AMF/x264/x265/SVT-AV1/OpenH264）、编码格式（H.264/HEVC/AV1）、帧率（15/24/30/48/60/自定义数值）、编码速度预设（最快 ↔ 极高画质）、关键帧间隔（秒） |
| 码率控制 | 控制模式（质量恒定 CRF/CQ、平均码率 VBR、固定码率 CBR）、质量值滑杆（0–51，CQ 模式）、目标码率（kbps，VBR/CBR 模式）、最大码率上限（kbps，VBR 模式）、帧率同步（CFR / VFR） |
| 画面与采集 | 输出缩放（原始 / 75% / 50% / 自定义）、像素格式（yuv420p / yuv444p）、采集方式（ddagrab / gfxcapture / gdigrab）、录制鼠标指针开关、开始录制时红框闪亮提示开关（默认开）、开始前 3 秒倒计时开关 |
| 音频 | 系统声音开关、播放设备选择（跟随默认 / 指定设备）、采样率（48 kHz / 44.1 kHz）、声道（立体声 / 单声道）、AAC 码率（128/192/256/320 kbps）；麦克风开关 + 设备（第二阶段） |
| 输出文件 | 容器（MP4 / MKV / MOV）、文件名模板（默认 `{date}_{time}_{name}`）、每次录制建独立子文件夹开关、磁盘剩余空间保护阈值 |

任何高级项被修改后，档位选择器显示为"自定义"，可一键"恢复为预设"。高级设置可"另存为我的预设"。

### 4.6 录制控制
- **开始**：大红圆按钮 / 全局热键 `F9`（可改）。可选 3 秒倒计时。
- **录制中**：主窗口自动收起为**迷你条**（置顶、可拖动）：`● 00:12:34 | 边界提示 | ⏸ | ■`；**各区域红色边框只在刚开始录制时亮一下（约 1.5 秒淡出）**，不常驻遮挡画面；中途如需确认位置，可点迷你条的边界图标再闪一次（也可在高级设置中关闭）。
- **防录入自身**：主窗口、迷你条、区域闪亮边框都调用 `SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)`，确保不出现在视频里（Spike S4 验证）。
- **停止**：再按一次 `F9` / 点 ■。显示"正在保存…"，完成后 Toast：`已保存 3 个视频 [打开文件夹]`。
- **磁盘空间保护**：开录前和录制中每 10 秒检查剩余空间，低于阈值提醒并可自动停止。

### 4.7 配置持久化
- 位置：`%APPDATA%\SplitRec\config.json`。
- 内容：上次显示器、区域布局（按显示器分别保存）、画质档位与高级参数、输出目录、热键、窗口位置。
- "布局方案"：可命名保存多套区域布局，一键切换。

### 4.8 系统声音（MVP）

- **默认开启**。主界面一个喇叭图标开关；旁边一个细小的电平条，表示"正在录到声音"。
- 来源：默认播放设备的 WASAPI 回环（高级里可选别的播放设备）；录制中途切换默认设备不跟随（第二阶段再做）。
- 每个区域视频都带**同一条**音轨：AAC 48 kHz 立体声，默认 192 kbps。
- **两个坑必须处理**：① 没有声音播放时回环不产生数据 → 必须补静音，保持时间轴连续；② 声卡时钟与系统时钟有漂移（每小时约 0.1–0.2 秒）→ 需要漂移校正。
- **两种实现，由 Spike S7 实测决定**：
  - 方案 A（首选）：Python 把 PCM 实时写入命名管道 → FFmpeg 作为第二路输入，用墙钟时间戳 + `aresample=async` 自动补静音、校正漂移，直接混入每个 MKV。崩溃时音频也在文件里。
  - 方案 B（兜底）：Python 自己补静音写 WAV，记录音视频起点时间差；停止时在"封装 MP4"这一步合进每个文件（AAC 只编码一次，再复制到各文件）。
- 验收：开头偏移 ≤ 40 ms，连续录 60 分钟漂移 ≤ 40 ms；静音时段长度正确；停止后各文件音轨时长与视频一致（差值 ≤ 1 帧）。
- 实现细节与代码骨架见全局 skill `ffmpeg-screen-capture` 的 `references/audio.md`。

---

## 5. UI / 视觉规范

### 5.1 设计原则
1. **一眼看懂**：主界面从上到下就是使用顺序 —— **① 框选区域 → ② 选画质 → ③ 点红色按钮**。
2. **红色只属于"录制"**：全界面只有录制按钮、录制计时、录制中的区域边框使用红色，其他一律黑/灰/白。
3. **空状态即引导**：没有区域时，缩略图中央显示大按钮"＋ 框选第一个区域"，录制按钮置灰并提示"先框选一个区域"。
4. **默认即正确**：不打开"高级"也能录出好视频。

### 5.2 色彩与字体 Token

| Token | 值 | 用途 |
|---|---|---|
| `bg` | `#0F0F10` | 窗口底色 |
| `surface` | `#1A1A1C` | 卡片/面板 |
| `surface-2` | `#242427` | 输入框、悬停 |
| `border` | `#2E2E32` | 分隔线、描边 |
| `text` | `#FFFFFF` | 主文字 |
| `text-2` | `#A0A0A8` | 次要文字、说明 |
| `text-3` | `#5A5A60` | 禁用 |
| `rec` | `#E53935` | 录制按钮、计时、开录闪亮边框 |
| `rec-hover` | `#FF4D4D` | 悬停 |
| `rec-press` | `#C62828` | 按下 |
| 区域框（未选中） | 白色 1px 虚线 60% 不透明 | 缩略图/遮罩 |
| 区域框（选中） | 白色 2px 实线 + 8 个手柄 | |
| 区域框（开录闪亮） | `rec` 2px 实线，亮起约 1.5 秒后淡出 | 不常驻，迷你条可按需再闪一次 |

- 字体：`Segoe UI` / `Microsoft YaHei UI`；数字（计时器、坐标、数值框）用等宽 `Cascadia Mono` / `Consolas`。
- 圆角 6px（控件）/ 10px（卡片）；间距 8px 栅格；图标统一线性风格（建议 Lucide 图标 SVG）。

### 5.3 主窗口线框（约 460 × 640）

```
┌──────────────────────────────────────────────┐
│  ● SplitRec               [ 显示器 1 ▾ ]   ⚙  │
├──────────────────────────────────────────────┤
│ ┌──────────────────────────────────────────┐ │
│ │        屏幕实时缩略图 (2 fps)             │ │
│ │   ┌─①──────┐   ┌─②────────────┐          │ │
│ │   │        │   │              │          │ │
│ │   └────────┘   └──────────────┘          │ │
│ └──────────────────────────────────────────┘ │
│  [ ＋ 框选区域 ]   [ ▦ 分屏模板 ▾ ]           │
│                                              │
│  ①  区域1   X [   0] Y [   0] W [ 960] H [1080]  ✕ │
│  ②  区域2   X [ 960] Y [   0] W [ 960] H [1080]  ✕ │
├──────────────────────────────────────────────┤
│  画质   [1] [2] [■3] [4] [5]        高级 ›    │
│         标准 · 30fps · 约 45 MB/分钟          │
│  声音   [🔊 系统声音 ● 开]   ▮▮▮▯▯             │
│  保存到 D:\Videos\SplitRec              📁    │
├──────────────────────────────────────────────┤
│                   ( ● )                      │
│              开始录制 · F9                    │
└──────────────────────────────────────────────┘
```

### 5.4 框选遮罩线框

```
┌──────────────────── 整个显示器（定格画面 + 40% 黑罩）───────────────────┐
│                                                                        │
│    ┌ ① 960×1080 ─────────┐      ┌ ② ─ ─ ─ ─ ─ ─ ─ ─ ┐                 │
│    □        (亮)         □      ╎      (亮, 虚线)     ╎                 │
│    │                     │      └ ─ ─ ─ ─ ─ ─ ─ ─ ─ ┘                 │
│    □──────□──────□───────□                                             │
│                       ┌────────────────────────────────────────────┐   │
│                       │ 自由 16:9 9:16 4:3 1:1 │ 数值 │ ✕ 取消 │ ✓ 完成 │   │
│                       └────────────────────────────────────────────┘   │
│                                                     [放大镜 ⊕ 1234,567] │
└────────────────────────────────────────────────────────────────────────┘
```

### 5.5 录制迷你条

```
┌───────────────────────────────┐
│ ●  00:12:34   3 个区域   ⏸  ■ │   ← 置顶、可拖动、不会被录进视频
└───────────────────────────────┘
```

> 开发前先用 `generative_ui` skill 做出可点击的 HTML 高保真原型，确认视觉后再写 Qt 代码（见第 9 节）。

---

## 6. 工程结构

```
SplitRec/
├─ TASKBOOK.md                  # 本文档
├─ README.md
├─ LICENSE                      # GPL-3.0-or-later
├─ THIRD_PARTY_NOTICES.md
├─ AGENTS.md                    # 给 AI 开发代理的项目规则（M0 创建）
├─ pyproject.toml
├─ ffmpeg.lock.json             # 发布用 FFmpeg 版本 + SHA-256
├─ spikes/                      # M0 技术验证脚本（s1_ddagrab.ps1 等）
├─ scripts/fetch_ffmpeg.py      # 按锁文件下载 FFmpeg
├─ src/splitrec/
│  ├─ __main__.py               # 入口：python -m splitrec
│  ├─ app.py                    # QApplication、DPI 感知、单实例
│  ├─ core/                     # 纯逻辑，不依赖 Qt，可 100% 单测
│  │  ├─ models.py              # Region / Profile / Session
│  │  ├─ presets.py             # 5 档预设 → 各编码器参数映射
│  │  ├─ encoder_probe.py       # 硬件编码器探测与缓存
│  │  ├─ ffmpeg_cmd.py          # 命令构建器（核心！）
│  │  ├─ estimate.py            # 文件大小估算
│  │  ├─ templates.py           # 分屏模板
│  │  └─ config.py              # 配置读写
│  ├─ engine/
│  │  ├─ base.py                # RecorderEngine 抽象接口
│  │  ├─ ffmpeg_engine.py       # 子进程、stdin 'q' 停止、-progress 解析
│  │  ├─ audio.py               # 系统声音：采集 → 管道/WAV（按 S7 结论）
│  │  └─ postprocess.py         # MKV→MP4、音频合流、分段拼接
│  ├─ platform/
│  │  ├─ base.py                # 跨平台接口（见 2.5）
│  │  ├─ win/
│  │  │  ├─ monitors.py         # 显示器枚举、DXGI 输出映射
│  │  │  ├─ capture_source.py   # ddagrab / gdigrab 参数
│  │  │  ├─ loopback.py         # WASAPI 回环
│  │  │  ├─ capture_exclude.py  # WDA_EXCLUDEFROMCAPTURE
│  │  │  └─ hotkeys.py          # RegisterHotKey + nativeEventFilter
│  │  ├─ mac/                   # 预留（M7）
│  │  └─ linux/                 # 预留（M7）
│  ├─ ui/
│  │  ├─ theme.qss              # 黑灰白红主题
│  │  ├─ main_window.py
│  │  ├─ preview_widget.py      # 缩略图 + 区域框联动
│  │  ├─ region_list.py
│  │  ├─ region_overlay.py      # 截图式框选遮罩（最复杂的 UI）
│  │  ├─ quality_bar.py         # 5 档选择 + 高级面板
│  │  ├─ mini_bar.py
│  │  └─ border_overlay.py      # 录制中红框
│  └─ resources/                # 图标、字体、ffmpeg/
├─ tests/
│  ├─ unit/                     # 命令构建、预设映射、坐标换算
│  └─ integration/              # 真实录 5 秒 + ffprobe 校验
└─ packaging/
   ├─ splitrec.spec             # PyInstaller
   └─ installer.iss             # Inno Setup
```

---

## 7. 关键技术难点与风险

| # | 难点 / 风险 | 对策 |
|---|---|---|
| 7.1 | **高 DPI / 多显示器坐标错位**（Qt 逻辑像素 vs 屏幕物理像素，不同显示器缩放比不同） | 进程设为 Per-Monitor DPI Aware V2；模型层只存物理像素；遮罩窗口逐显示器创建；单测覆盖 100%/125%/150%/200% |
| 7.2 | **硬件编码器并发路数上限**（GeForce 消费卡有会话数限制，新驱动约 8 路，旧驱动 3–5 路） | 探测时实测可开路数；超出部分自动回落 x264 并在 UI 提示 |
| 7.3 | **4K@60 多区域 CPU/内存带宽压力**（Plan A 需把整帧拷回内存） | Spike S6 基准测试；不达标时启用 Plan B（GPU 裁剪）或降低采集帧率 |
| 7.4 | **区域尺寸必须偶数**、部分编码器有最小尺寸 | 模型层强制对齐；构建命令前校验 |
| 7.5 | **优雅停止**：直接杀进程会导致文件损坏 | stdin 写 `q`；超时 10 秒后再强杀；录制用 MKV 兜底 |
| 7.6 | **系统声音（MVP）**：FFmpeg 主线无 WASAPI loopback 输入；静音时无数据；时钟漂移 | 见 4.8：PyAudioWPatch 采集 + 命名管道实时混入（方案 A）或停止后合流（方案 B），S7 实测决定 |
| 7.7 | **暂停**：FFmpeg CLI 不支持暂停 | 暂停 = 结束当前分段，继续 = 新分段；停止后用 concat 无损拼接 |
| 7.8 | **自身窗口被录进去** | `WDA_EXCLUDEFROMCAPTURE`（Win10 2004+）；Spike S4 验证 ddagrab 是否遵守 |
| 7.9 | **独占全屏游戏**无法用 DXGI 捕获 | 文档中说明，建议无边框窗口化；后期可加 `gfxcapture` 窗口捕获模式 |
| 7.10 | **FFmpeg 许可证与版本** | 已定：项目 GPL-3.0-or-later + 固定版本的 GPL 稳定版 FFmpeg + 同 Release 附源码，见 2.6 |
| 7.11 | **任一路编码器初始化失败会拖垮全部输出**（实测：一路失败 → 所有文件 "Nothing was written"） | 开录前用探测结果为每路选编码器；NVENC 超出并发数的区域自动降级到 QSV/x264；日志读**第一条**错误而不是最后一条 |
| 7.12 | **屏幕锁定 / UAC 安全桌面 / 非交互会话时 ddagrab 拒绝访问**（实测） | 捕获该错误给出明确提示；监听会话解锁事件后可自动重试；自动化测试用 `testsrc2` 代替真实采集 |

---

## 8. 里程碑与任务拆解

每个里程碑都有**可验证的验收标准**，未达标不进入下一阶段。

### M0 · 技术验证（Spike）与项目骨架 —— 约 2 天

| ID | 任务 | 验收标准 |
|---|---|---|
| S1 | 手写 FFmpeg 命令：ddagrab → split → 3 个 crop → 3 个文件 | ✅ **已完成**（用户实测通过：`nvenc_nvenc_x264` 与 `nvenc_qsv_x264` 两组 3 个文件帧数均为 90/90/90，`frame_spread=0`；发现编码器启动延迟导致首帧时长拉长，待在引擎启动/CFR 处理中解决） |
| S2 | 编码器探测脚本：NVENC/QSV/AMF/x264 试编码 + 并发路数测试 | ✅ **已完成**（`probe_encoders.py`，结果见第 0 节） |
| S3 | DPI 坐标验证：125%/150% 缩放下框选一个区域，录出的画面与框选一致 | 偏差 0 像素 |
| S4 | `WDA_EXCLUDEFROMCAPTURE` 窗口是否会出现在 ddagrab 录像中 | 录像中看不到该窗口 |
| S5 | 优雅停止 + MKV→MP4 转封装；强杀进程后 MKV 仍可播放 | 两种情况文件均可正常播放 |
| S6 | 性能基准：1080p/1440p/4K × 30/60fps × 1/2/4/8 区域，Plan A vs Plan B | 记录 CPU/GPU/丢帧率表格，确定默认链路 |
| S7 | 系统声音：PyAudioWPatch 回环 + 方案 A（命名管道实时混入）vs 方案 B（停止后合流） | 按 4.8 的验收标准测 10 分钟与 60 分钟两档，选定方案 |
| S8 | 选定并锁定发布用 FFmpeg 稳定版（GPL），写 `ffmpeg.lock.json` + 下载脚本 | 新版本上 `probe_encoders.py` 与 S1 命令全部通过 |
| T0 | 建立 `pyproject.toml`（GPL-3.0-or-later）、目录骨架（含 `platform/base.py` 接口）、ruff/pytest、`AGENTS.md`、`LICENSE`；GitHub Actions 三平台跑核心单测 | `uv run pytest` 在 Windows/macOS/Ubuntu 均通过 |

### M1 · 录制引擎（无 UI，命令行可用）—— 约 3 天

| ID | 任务 | 验收标准 |
|---|---|---|
| E1 | `models.py` + `presets.py` + `ffmpeg_cmd.py` | 单测覆盖 5 档 × 4 编码器 × 1–8 区域的命令生成 |
| E2 | `FfmpegEngine`：启动、进度解析（fps/丢帧/时长）、优雅停止、异常上报 | 状态机所有转移有单测/集成测 |
| E3 | `postprocess.py`：MKV→MP4 | 转封装后画质无损、可拖动进度条 |
| E4 | CLI：`python -m splitrec record --config layout.json --seconds 10` | 输出 N 个 MP4，集成测试自动 ffprobe 校验尺寸/帧率/帧数（`verify_outputs.py`） |
| E5 | 系统声音接入引擎（按 S7 选定方案），每个输出带同一音轨 | `verify_outputs.py --expect-audio` 通过；满足 4.8 的同步验收 |

### M2 · 框选遮罩 —— 约 4 天

| ID | 任务 | 验收标准 |
|---|---|---|
| O1 | 定格截图 + 黑罩 + 拖拽新建矩形 + 尺寸标签 | 流畅 60fps 重绘，无闪烁 |
| O2 | 8 手柄缩放、移动、Shift 锁比例、Alt 中心缩放、方向键微调 | 全部交互可用 |
| O3 | 连续多框、编号徽标、选中/删除、比例工具条、数值输入 | 一次进入可画 ≥ 8 个区域 |
| O4 | 放大镜 | 显示坐标与像素网格 |
| O5 | 多显示器、不同 DPI | S3 标准在 UI 中复现通过 |

### M3 · 主窗口与画质 —— 约 4 天

| ID | 任务 | 验收标准 |
|---|---|---|
| U1 | `theme.qss` 主题 + 主窗口布局（按 5.3 线框） | 与 HTML 原型视觉一致 |
| U2 | 缩略图预览 + 区域框与列表**双向联动** | 改数值 ⇄ 框实时同步 |
| U3 | 5 档画质选择器 + 体积估算 + 高级面板 + "自定义"状态 | 切档立即反映到估算 |
| U4 | 配置持久化、布局方案保存/切换 | 重启后完整恢复 |
| U5 | 空状态引导、错误提示文案 | 新用户无说明书可在 30 秒内完成首次录制（找 1–2 人实测） |

### M4 · 录制体验 —— 约 3 天

| ID | 任务 | 验收标准 |
|---|---|---|
| R1 | 全局热键（开始/停止、框选） | 其他程序在前台时依然有效 |
| R2 | 迷你条 + 计时 + 开录红框闪亮提示（1.5 秒淡出，迷你条可再闪）+ 防录入自身 | 录像中不出现任何 SplitRec 界面，录制过程红框不常驻 |
| R3 | 倒计时、磁盘空间保护、完成 Toast + 打开文件夹 | — |
| R4 | 长时间稳定性：4 区域连续录 2 小时 | 无崩溃、无明显内存增长、音画/帧数正常 |

**🎯 MVP 完成点（M0–M4）**

### M5 · 第二阶段功能 —— 约 5 天
麦克风（混音/分轨）、分屏模板、整屏额外输出、暂停/继续、单区域画质覆盖、窗口吸附、跟随默认播放设备切换。

### M6 · 开源发布 —— 约 3 天
- 打包：PyInstaller onedir 起步（体积/启动不满意再按 `generating-python-installer` skill 换 Nuitka）→ Inno Setup 安装包 + 便携版 zip。
- 合规：`LICENSE`（GPL-3.0）、`THIRD_PARTY_NOTICES.md`、FFmpeg 许可证与源码随 Release 附带（见 2.6）。
- GitHub：README（中英）、截图/GIF、CONTRIBUTING、Issue 模板；GitHub Actions 自动构建 Release。
- 干净 Windows 虚拟机安装测试。

### M7 · 跨平台（规划，不排期）
macOS（avfoundation → ScreenCaptureKit、VideoToolbox、屏幕录制权限）→ Linux X11 → Linux Wayland（PipeWire 门户）。

---

## 9. AI 协作与 Skill 使用计划

### 9.1 全局 skill（已安装到 `~/.gemini/config/skills/`）

原则：网上有现成好用的就直接用；没有或不好用的才自己写，自己写的准备开源。

| Skill | 来源 | 许可证 | 状态 | 用在哪里 |
|---|---|---|---|---|
| `ffmpeg-screen-capture` | **自建**（[desktop-capture-skills](../desktop-capture-skills)） | MIT | 已安装（目录链接，改仓库即生效） | 引擎：采集源、多路输出、编码器探测（`probe_encoders.py`）、画质映射、优雅停止、系统声音、许可证、排错、输出校验（`verify_outputs.py`） |
| `pyside6-desktop` | **自建**（同上） | MIT | 已安装（目录链接） | UI：物理像素/DPI、框选遮罩参考实现（已离线测试通过）、防录入自身、全局热键、单实例、深色 QSS、测试策略 |
| `ffmpeg` | 现成：[n0an/ffmpeg-skill](https://github.com/n0an/ffmpeg-skill) | MIT | 已安装 | 通用转码、封装、音频处理配方 |
| `generating-python-installer` | 现成：[affaan-m/everything-claude-code](https://github.com/affaan-m/everything-claude-code) | MIT | 已安装 | M6：Nuitka/PyInstaller + Inno Setup 打包、dist 瘦身 |
| `windows-desktop-e2e` | 现成：同上 | MIT | 已安装 | M3–M4：pywinauto / UI Automation 端到端测试 |
| `pyside6-mcp` | 现成：[com55/pyside6-mcp](https://github.com/com55/pyside6-mcp) | MIT | skill 已安装；**MCP 服务器需你手动注册**（见下） | AI 直接启动、截图、点击运行中的 SplitRec 做界面验证 |

调研过但没采用：`kajisho5/ffmpeg-skill`（偏视频剪辑，带 42 个工具的 MCP，太重，不涉及录屏）；`aminechraibi/pyqt6-ui-designer`（没有许可证文件、面向 PyQt6、偏企业后台风格）。Marketplace 中没有相关插件。

**写自建 skill 时就发现并修正的问题**（已写进 skill，避免以后重复踩坑）：
- 第一次 spike 里 QSV/NVENC "失败"，其实根因是 ddagrab 被拒绝访问 → 规则："读**第一条**错误，不是最后一条"。
- 任一路编码器失败会拖垮全部输出 → 规则："先探测，再按路分配编码器"。
- `libopenh264` / `libx265` 不接受 nv12 → 探测脚本按编码器自动换像素格式，避免误判。

**pyside6-mcp 的 MCP 注册**（全局 MCP 配置文件受保护，我没有改，需要你在 Antigravity 的 MCP 设置里加）：

```json
{ "mcpServers": { "pyside6": { "command": "uvx", "args": ["pyside6-mcp"] } } }
```

### 9.2 内置 skill 与命令

| Skill / 命令 | 用在哪里 |
|---|---|
| `generative_ui` | M0：做可交互的 HTML 高保真原型（主窗口、遮罩、迷你条），先定视觉再写 Qt |
| `/plan` | 每个里程碑开工前生成实现计划 |
| `/teamwork` / `run-workflow` | M1（引擎）与 M2（遮罩）互不依赖，可并行；多角度代码审查 |
| `/goal` | M4 的 2 小时稳定性测试、S7 的 60 分钟音画同步测试、M6 打包 |
| `/learn` | 新踩的坑沉淀为规则 |

### 9.3 项目级规则 `AGENTS.md`（T0 创建）

- 坐标只存物理像素，按屏幕记录；UI 内才换算成逻辑坐标。
- `core/` 禁止 import Qt；平台相关代码只能放在 `platform/<os>/`。
- 所有 FFmpeg 参数必须经 `ffmpeg_cmd.py` 构建，并有快照测试。
- 不硬依赖 libx264；编码器一律来自探测结果。
- 提交前跑 `ruff` + `pytest`；改动采集/编码链路后跑 `verify_outputs.py`。
- 新增第三方依赖时同步更新 `THIRD_PARTY_NOTICES.md` 并核对与 GPL-3.0 兼容。

---

## 10. 测试策略

| 层 | 方法 |
|---|---|
| core | 纯函数单测：命令构建快照测试（golden file）、预设映射、偶数对齐、坐标换算、体积估算 |
| engine | 集成测试：真实录制 5 秒 → ffprobe 校验每个输出的宽高、帧率、帧数一致性、可解码 |
| UI | pytest-qt：区域列表 ⇄ 预览联动、档位切换、遮罩键盘交互 |
| 手工 | 多显示器 + 混合 DPI；N/A/I 三家显卡（至少测本机）；2 小时长录；磁盘写满；拔显示器 |
| 可用性 | 让 1–2 个没用过的人零指导完成"框两个区域并录 10 秒"，记录卡点 |

---

## 11. 决策记录

| # | 决策 | 结论（2026-11-26 确认） |
|---|---|---|
| 1 | 技术栈 | Python 3.12 + PySide6 + FFmpeg |
| 2 | 软件名 | SplitRec |
| 3 | 音频 | 系统声音进 MVP；麦克风放第二阶段 |
| 4 | 平台 | 先做 Windows；按 2.5 预留跨平台接口，macOS/Linux 列入 M7 |
| 5 | 分发 | 开源：GPL-3.0-or-later + 固定版本的 GPL 稳定版 FFmpeg（2.6） |
| 6 | Skill | 现成的直接装（4 个），缺的自建并开源（2 个，MIT） |
| 7 | GitHub 仓库 | 主仓库：[AliothChen555-star/SplitRec](https://github.com/AliothChen555-star/SplitRec)；Skill 仓库：[AliothChen555-star/desktop-capture-skills](https://github.com/AliothChen555-star/desktop-capture-skills)（均已创建并推送初始提交） |

**待处理小项（不阻塞 M0 开工）**：
1. 在 Antigravity 的 MCP 设置里正确注册 `pyside6-mcp`（新建服务器，不要填在 Allow 白名单行里，见 9.1）。

下一步：**M0** —— T0 项目骨架 → HTML 原型 → S3–S8 spike。
