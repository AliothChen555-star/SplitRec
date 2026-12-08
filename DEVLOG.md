# SplitRec 开发日志（DEVLOG）

记录 SplitRec 从立项、技术验证、核心引擎、桌面界面到历次实机打磨的完整过程。每条记录写清 **做了什么、怎么做的、踩了什么坑、如何验证**。

---

## 2026-11-25 · 立项勘察与任务指导书 v0.1

### 做了什么
- 勘察本机开发环境（FFmpeg、Python 3.12/3.13、.NET 8/9、硬件编码器与采集滤镜支持情况）。
- 新建 `SplitRec` 项目目录，完成第一版任务指导书 [TASKBOOK.md](TASKBOOK.md)（v0.1）。

### 怎么做的
- 实测本机 FFmpeg（2026-08 master GPL 构建）已内置 `ddagrab` / `gfxcapture` 采集滤镜，以及 NVENC / QSV / AMF / D3D12VA / MediaFoundation 硬件编码和 `libx264` / `libopenh264` / `libsvtav1` 软件编码。
- 对比 Python+PySide6+FFmpeg、C+++Qt、C#+WPF、Rust+Tauri 四个方案，确定推荐 **Python 3.12 + PySide6 + FFmpeg CLI 子进程**——视频采集、裁剪、编码全在 FFmpeg/GPU 原生链路完成，Python 仅做 UI 与进程编排，不碰单帧像素数据。
- 设计 5 档画质预设（按 CRF/CQ 恒定质量映射）、截图式拖拽框选交互、黑灰白红极简视觉规范与 M0–M6 里程碑。

---

## 2026-11-26 ~ 2026-11-27 · 决策定型、Skill 生态建设与基础技术验证（S1/S2）

### 做了什么
- 确认全部 6 项立项决策并更新 `TASKBOOK.md` 至 v0.2：
  1. 技术栈：Python 3.12 + PySide6 + FFmpeg；
  2. 项目名：`SplitRec`；
  3. 音频：系统声音进 MVP，麦克风原计划放二期（后于 12-08 提前实装）；
  4. 平台：Windows 首版，从第一天按 `platform/base.py` 预留 macOS / Linux 接口；
  5. 开源协议：**GPL-3.0-or-later**，发布时锁定 BtbN 稳定版 GPL FFmpeg 并随 Release 附对应源码，同时代码不硬依赖 `libx264` 以兼容 LGPL 构建；
  6. Skill：优先复用高质量开源 skill，缺失的桌面录屏领域 skill 自建并开源。
- 调研并评估社区 skill，安装 4 个现成 MIT skill（`ffmpeg`、`generating-python-installer`、`windows-desktop-e2e`、`pyside6-mcp`），并自建开源仓库 [desktop-capture-skills](https://github.com/AliothChen555-star/desktop-capture-skills)（MIT，提交 `b53bbb8`），包含 `ffmpeg-screen-capture` 与 `pyside6-desktop` 两个全局 skill 及自动探测/校验脚本。
- 完成 Spike **S2（编码器真实试编码探测）** 与 **S1（合成源多路输出图验证）**，并编写用户本机运行的 [spikes/s1_ddagrab.ps1](spikes/s1_ddagrab.ps1)。

### 怎么做的
- 编写标准库零依赖脚本 `probe_encoders.py` 与 `verify_outputs.py`，不用 `ffmpeg -encoders` 盲信编译列表，而是用 `testsrc2` 真实试编码 15 帧并压测并发会话数。
- 编写离屏 `PySide6` 冒烟脚本验证 `pyside6-desktop` skill 中的 `RegionOverlay` 参考代码在 DPR 1.0 / 1.5 下的坐标换算与绘制。

### 踩坑与实测结果
- **本机编码器实测**：NVENC（H.264/HEVC/AV1）单进程 8 路并发全部通过；QSV（H.264/HEVC）、MF、x264、x265、OpenH264、SVT-AV1 可用；AMF 与 `av1_qsv` 不可用。
- **关键坑 #1**：单条 FFmpeg 命令里只要有一路编码器初始化失败，全部输出都会变成空文件（`Nothing was written`），且 stderr 尾部全是连锁报错，必须看**第一条错误**。已写入 skill 与后续引擎设计。
- **关键坑 #2**：`libopenh264` / `libx265` / `libsvtav1` 不接受 `nv12` 输入，需要按编码器自动切换 `yuv420p`。
- **关键坑 #3**：AI 沙箱不是交互桌面会话，`ddagrab` 会报 `Desktop duplication access denied`；改由 `testsrc2` 做自动化 CI 测试，真实桌面采集由本机脚本验证。

---

## 2026-12-03 · S1 真实采集通过、GitHub 建库、HTML 原型与 M0 骨架

> 相关提交：`ceea6b4` · `b275cc5` · `c3ff963` · `011b0e5`

### 做了什么
1. **S1 真实 `ddagrab` 多区域采集实测通过**（`b275cc5`）：用户本机运行 `spikes/s1_ddagrab.ps1`，`nvenc+nvenc+x264` 与 `nvenc+qsv+x264` 两组均输出 3 个区域文件，帧数严格一致（`90/90/90`，`frame_spread = 0`）。
2. **创建并推送两个 GitHub 公开仓库**：
   - 主仓库：`https://github.com/AliothChen555-star/SplitRec`
   - Skill 仓库：`https://github.com/AliothChen555-star/desktop-capture-skills`
3. **完成可交互 HTML 高保真原型**（依据 `frontend-design`、`ui-ux-pro-max`、`generative_ui` 规范）：包含主窗口、全屏框选遮罩、录制中迷你条三个可交互视图。
4. **搭建 M0 项目骨架**（`c3ff963`）：`pyproject.toml`、官方 `GPL-3.0` `LICENSE`、`THIRD_PARTY_NOTICES.md`、`AGENTS.md`、`src/splitrec/` 分层目录（`core/`、`engine/`、`platform/`、`ui/`）、三平台 GitHub Actions CI（`.github/workflows/ci.yml`）与核心模型单测。
5. **吸收原型评审意见并同步模型**（`011b0e5`）：
   - 红色边框改为**仅在开始录制时亮一下（约 1.5 秒淡出隐藏）**，不再常驻遮挡屏幕，并在迷你条留「闪亮边界」按钮按需复看；
   - 高级设置全面扩展为 5 个分组标签页（视频编码 / 码率控制 / 画面采集 / 音频 / 输出文件），同步扩展 `RecordingProfile` 字段。

### 怎么做的
- 严格遵守架构隔离：`core/` 零 Qt / 零 OS API 导入，`platform/base.py` 用 `Protocol` 定义 6 个跨平台接口（显示器、采集源、回环音频、窗口防录、全局热键、编码器候选）。
- `Region.normalized(screen_w, screen_h)` 在模型层强制物理像素边界裁剪与偶数宽高对齐（`& ~1`），从源头杜绝 yuv420 奇数尺寸编码失败。

### 验证结果
- `ruff check src tests` 0 报错；`pytest tests/unit` 5/5 通过。

---

## 2026-12-03 · M1 无 UI 录制引擎与命令行工具

> 相关提交：`7201b80`

### 做了什么
实现完整可用的无 UI 录制引擎与 CLI（`python -m splitrec probe` / `python -m splitrec record --config layout.json`）：
- [src/splitrec/core/presets.py](src/splitrec/core/presets.py)：5 档预设与全部高级覆盖参数（CQ/CRF、VBR+最大码率、CBR、速度预设、关键帧间隔、CFR/VFR、`yuv420p/yuv444p`、HEVC `hvc1` 标签），覆盖 NVENC / QSV / AMF / VideoToolbox / x264 / x265 / SVT-AV1 / OpenH264。
- [src/splitrec/core/estimate.py](src/splitrec/core/estimate.py)：按区域总像素、缩放、帧率、画质档位/码率与编码格式估算 `MB/分钟`。
- [src/splitrec/core/encoder_probe.py](src/splitrec/core/encoder_probe.py)：真实试编码探测、JSON 缓存与 `assign_encoders_for_regions()` 并发上限自动溢出分配（NVENC 满额后自动落到 QSV/x264/OpenH264）。
- [src/splitrec/core/ffmpeg_cmd.py](src/splitrec/core/ffmpeg_cmd.py)：单采集多输出 `-filter_complex` 命令构建器、跨平台文件名清洗、AAC 单次音频编码命令、无损 MKV→MP4 `+faststart` 转封装命令。
- [src/splitrec/platform/win/capture_source.py](src/splitrec/platform/win/capture_source.py)：Windows `ddagrab` / `gfxcapture` / `gdigrab` 采集源，以及供 CI/集成测试用的 `SyntheticCaptureSourceBuilder`（`testsrc2`）。
- [src/splitrec/platform/win/loopback.py](src/splitrec/platform/win/loopback.py)：基于 `PyAudioWPatch` 的 WASAPI 系统声音回环录制器，使用主时钟静音补齐线程解决无声期间 WASAPI 不发包导致的时长缩短与音画漂移。
- [src/splitrec/engine/ffmpeg_engine.py](src/splitrec/engine/ffmpeg_engine.py) & [src/splitrec/engine/postprocess.py](src/splitrec/engine/postprocess.py)：完整录制状态机（`IDLE → PREPARING → RECORDING → STOPPING → FINALIZING → IDLE/ERROR`）、`-nostats -progress pipe:1` 进度解析、全量 `ffmpeg.log` 落盘与首条根因提取、`stdin` 写入 `q` 优雅停止、先录 MKV 防崩溃再秒转 MP4。

### 踩坑与优化
- PowerShell 写出的 UTF-8 JSON 带 BOM，导致 `json.loads` 报错 → `_load_layout` 统一改为 `encoding="utf-8-sig"`。
- 首次执行 `record` 时探测全部 14 个编码器 × 8 并发耗时过长 → 优化 `_ensure_probe()` 只按当前 `profile` 所需候选与实际区域数量探测并写入缓存，启动降到秒级。

### 验证结果
- 新增 59 项单测与 1 项真实 3 区域 FFmpeg 录制 + AAC 音轨合流 + MP4 封装集成测试；`pytest` **64/64 通过**（3 路输出 `60/60/60` 帧完全一致）。
- CLI 端到端录 2 区域经 `verify_outputs.py` 校验：`640×720`、`30 fps`、`45/45` 帧、`frame_spread = 0`、`ok: true`。

---

## 2026-12-03 · M2–M4 PySide6 桌面端 MVP 全量实装

> 相关提交：`5cffc53`

### 做了什么
完成可直接启动使用的完整 Windows 桌面软件（`python -m splitrec`）：
- **核心补充**：[templates.py](src/splitrec/core/templates.py)（左右/上下/四宫格/三栏/9:16 竖屏/整屏模板）、[config.py](src/splitrec/core/config.py)（基于 `platformdirs` 的 JSON 配置与区域布局持久化）。
- **Windows 原生集成**：
  - [monitors.py](src/splitrec/platform/win/monitors.py)：显示器枚举与物理分辨率换算；
  - [capture_exclude.py](src/splitrec/platform/win/capture_exclude.py)：`ctypes` 调用 `SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)` 让主窗口、迷你条、闪亮红框均不出现在录像里；
  - [hotkeys.py](src/splitrec/platform/win/hotkeys.py)：`RegisterHotKey` + `QAbstractNativeEventFilter` 全局热键（`F9` 录停、`Ctrl+Shift+A` 框选）。
- **M2 截图式全屏框选遮罩**（[region_overlay.py](src/splitrec/ui/region_overlay.py)）：定格截图 + 50% 黑罩挖洞（`QPainterPath.subtracted` 保证重叠区域保持原亮）、拖拽新建多框、拖动移动、8 手柄缩放（`Shift` 锁比例 / `Alt` 中心缩放）、15×15 像素放大镜与坐标条、底部比例浮动工具条、方向键 ±1px / `Shift+方向键` ±10px / `Ctrl+方向键` 调尺寸、`Delete` / 右键删框、`Enter` 确认、`Esc` 取消。
- **M3 主窗口与画质**（[theme.py](src/splitrec/ui/theme.py)、[preview_widget.py](src/splitrec/ui/preview_widget.py)、[region_list.py](src/splitrec/ui/region_list.py)、[quality_panel.py](src/splitrec/ui/quality_panel.py)、[main_window.py](src/splitrec/ui/main_window.py)）：Token 化黑灰白红 QSS + 单色矢量 SVG 图标、预览与列表双向联动、滚轮微调、5 档分段器 + 5 标签折叠高级面板 + 「自定义」状态与一键重置。
- **M4 录制体验**（[border_flash.py](src/splitrec/ui/border_flash.py)、[mini_bar.py](src/splitrec/ui/mini_bar.py)、[app.py](src/splitrec/app.py)）：开录红框 1.5 秒淡出自动隐藏（鼠标穿透 + 防录入自身）、置顶可拖动迷你条（实时计时、区域数、闪亮边界、停止）、系统托盘完成通知、磁盘剩余空间保护、Per-Monitor DPI `PassThrough` 与 `QLocalServer` 单实例。

### 踩坑与验证
- `test_core_does_not_import_qt` 原先检查 `sys.modules`，引入 `pytest-qt` 后被插件预导入干扰 → 改为 AST 静态扫描 `src/splitrec/core/*.py` 全部导入语句，更严格且不受测试插件影响。
- `ruff` 0 报错；`pytest`（单测 + FFmpeg 集成测 + 5 项离屏 `pytest-qt` UI 测试）**77/77 通过**。

---

## 2026-12-08 · 实机反馈修复 #1：多显示器同时录制、胶囊开关与防拉伸布局

> 相关提交：`134db26`

### 做了什么
针对首次实机试用的三项核心反馈进行系统修复：
1. **多显示器同时分区录制**：不再局限于单个显示器内分割，支持同时在显示器 1 和显示器 2 各自框选多个区域，一键同步录出全部区域的独立视频。
2. **替换系统声音与高级设置开关**：自绘极简圆角胶囊开关 [widgets.py](src/splitrec/ui/widgets.py)（`ToggleSwitch`），替换此前显示为纯白方块的 `QCheckBox`。
3. **彻底消除窗口莫名上下拉伸**：重构主窗口布局结构，无论增删区域、展开/收起高级设置还是切换 5 个标签页，窗口高度严格不动。

### 怎么做的
- **引擎多屏同采**：
  - `Region` 新增 `monitor_id` 字段，`SessionConfig` 新增 `monitors: dict[str, MonitorInfo]`；
  - `build_recording_command` 支持 `dict[str, CaptureInputSpec]`，按显示器分组在同一条 `-filter_complex` 里放入多个采集源（如 `ddagrab=output_idx=0` 与 `ddagrab=output_idx=1`），各自 `split` + `crop` 到统一输出序列 `[v0..vN]`，单 FFmpeg 进程同步编码；
  - 多输入源（如 `testsrc2` / `gdigrab`）自动按输入顺序重写 `[0:v]` → `[k:v]` 索引。
- **界面多屏联动**：
  - `MainWindow._regions` 统一保存全部显示器的区域；顶部下拉框只切换当前预览/框选对象，不丢弃其他屏幕区域；
  - `RegionListWidget` 展示全部屏幕的区域并在多屏时显示 `屏1`/`屏2` 徽标，点击跨屏行自动切换预览屏；
  - `BorderFlashOverlay` 按显示器分别创建，开录时在所有含区域的显示器上同步闪亮 1.5 秒红框。
- **布局稳定性重构**：
  - `MainWindow` 拆为 **固定顶部标题栏（48px） + 中间无边框 `QScrollArea` 滚动区 + 底部固定红色录制栏（108px）**；
  - 预览区（184px）、区域列表（118px）、高级设置 5 标签页（228px）全部锁死固定高度；所有 `QComboBox` 设置 `AdjustToMinimumContentsLengthWithIcon` 防止长文本撑宽横向。

### 截屏自检额外抓出的 5 个视觉 Bug
在离屏渲染真实 `MainWindow` 截图并用视觉检查时，一次性发现并修掉了：
1. `RegionListWidget` 旧行只调 `deleteLater()` 导致首行短暂重影 → 改为 `hide(); setParent(None); deleteLater()`；
2. `_RegionRow` 选中样式写 `QFrame { ... }` 误伤了继承自 `QFrame` 的子 `QLabel` 徽标和 `X/Y/W/H` 标签 → 改为按 `#region_row_N` 精确限定；
3. `QComboBox` 长选项撑破滚动区宽度导致右侧按钮裁切 → 限制 `SizeAdjustPolicy`；
4. 红色录制圆按钮 3px 边框导致视觉微裁切 → 内径改为 `58px + 3px border = 64px` 完美正圆；
5. 预览右下角分辨率文字略微溢出边框 → 改为 `canvas.adjusted(0, 0, -6, -4)` 右下对齐。

### 验证结果
- 新增双屏 3 区域真实 FFmpeg 集成测试（三路 `45/45/45` 帧完全同步）与窗口高度锁定 UI 测试；`pytest` **80/80 通过**。

---

## 2026-12-08 · 实机反馈修复 #2：混合 DPI 跨屏预览/遮罩缩在左上角

> 相关提交：`3ce053a`

### 做了什么
修复在混合缩放多屏环境下（实测本机为 **显示器 1：1920×1080 @ 100%** + **显示器 2：2560×1440 @ 150%**）切换显示器后预览画面缩在左上角、框选遮罩与红框尺寸错位的问题。

### 怎么做的（根因定位与修复）
1. **预览缩略图缩角根因**：`显示器 2` 的 `screen.grabWindow(0)` 返回的 `QPixmap` 带有 `devicePixelRatio = 1.5`。此前 `pixmap.scaled(canvas_w, canvas_h)` 继承了 `1.5` 的 DPR，在 100% 主窗口绘制时被 Qt 按 `1 / 1.5` 二次缩小到左上角 66%×66%。
   - **修复**（[preview_widget.py](src/splitrec/ui/preview_widget.py)）：按窗口自身 `self.devicePixelRatioF()` 计算目标像素并显式 `scaled.setDevicePixelRatio(widget_dpr)` 再铺满 `canvas.toRect()`。
2. **框选遮罩与红框跨 DPI 漂移根因**：无边框窗口默认先在主屏 DPI 下创建再 `setGeometry` 移到 150% 副屏，会被 Windows 跨 DPI 重缩放；且分数缩放 `1707 × 1.5 = 2560.5` 直接乘除 `dpr` 存在舍入误差。
   - **修复**（[region_overlay.py](src/splitrec/ui/region_overlay.py)、[border_flash.py](src/splitrec/ui/border_flash.py)）：创建 `winId()` 后先调 `windowHandle().setScreen(screen)` 再 `setGeometry`，并在 `showEvent` 二次校准；背景截图改用显式源/目标矩形 `drawPixmap(QRectF(self.rect()), shot, QRectF(shot.rect()))`；物理↔逻辑坐标改按 `bounds / widget.size()` 精确比例换算。
3. **显示器偶数物理尺寸**（[monitors.py](src/splitrec/platform/win/monitors.py)）：对分数 DPI 算出的物理宽高统一四舍五入到最近偶数。

### 验证结果
- 新增像素级回归测试 `test_mixed_dpi_preview_and_overlay_fill_full_canvas_not_top_left`：用 `2560×1440 @ 150%` 绿色截图渲染进 100% 窗口的 `PreviewWidget` 与 `RegionOverlay`，直接采样右下角 85% 位置像素断言完全铺满；`pytest` **81/81 通过**。

---

## 2026-12-08 · 实机反馈修复 #3：实时系统声音电平条

> 相关提交：`c371007`

### 做了什么
把系统声音行右侧的静态文字 `"WASAPI 就绪"` 替换为真正随系统播放音量实时跳动的 10 格极简电平条。

### 怎么做的
- [loopback.py](src/splitrec/platform/win/loopback.py)：新增 `WasapiLevelMonitor`，监听当前所选播放设备的 WASAPI 回环流，对 int16 采样每 4 点抽样算 RMS 振幅（极低 CPU 占用），快攻慢落平滑，并在 WASAPI 静音停止回调超过 80ms 后自动衰减归零。
- [widgets.py](src/splitrec/ui/widgets.py)：新增自绘 `AudioLevelMeter`（10 格圆角竖条，白格 + 末两格高音量红色峰值；关闭时自动变暗归零）。
- `MainWindow` 用 60ms 定时器驱动电平条，开录时自动停止空闲监听让出音频通道，停录或报错后自动恢复。

### 验证结果
- `pytest` **81/81 通过**。

---

## 2026-12-08 · 音频功能完善：双通道音频混音面板（系统声音 + 麦克风）

> 相关提交：`9ab30ca`

### 做了什么
把原定第二阶段的麦克风与完整音源配置提前实装到位：
- 主界面新增独立双通道「音频源与音量」面板（[audio_panel.py](src/splitrec/ui/audio_panel.py)），**系统声音**与**麦克风**各自独立提供：开关、设备下拉选择、**0%–200% 音量增益滑杆**、10 格实时电平条，顶部支持一键**「刷新设备」**（热插拔耳机/USB 麦无需重启）。
- 高级设置 → 音频标签页新增**多音源输出模式**：
  - **混音为单条音轨（默认）**：按各自音量与相对起录偏移自动混音并加 `alimiter` 软限幅防爆音，普通播放器开箱即听；
  - **保存为独立多音轨**：输出文件中同时写入带标题标签的两条独立 AAC 音轨（`System Audio` / `Microphone`），方便剪映 / PR / 达芬奇后期分轨调音。

### 怎么做的
- [models.py](src/splitrec/core/models.py) & [estimate.py](src/splitrec/core/estimate.py)：新增 `system_audio_volume`、`record_mic_audio`、`mic_device`、`mic_volume`、`audio_track_mode`，体积估算同步计入单/双音轨。
- [loopback.py](src/splitrec/platform/win/loopback.py)：新增 `MicAudioRecorder` 与 `MicLevelMonitor`；设备枚举优先按 WASAPI Host API 过滤非回环输入设备并按名去重，避免 MME/DirectSound 重复项刷屏。
- [ffmpeg_cmd.py](src/splitrec/core/ffmpeg_cmd.py) & [postprocess.py](src/splitrec/engine/postprocess.py) & [ffmpeg_engine.py](src/splitrec/engine/ffmpeg_engine.py)：
  - 新增 `AudioTrackSpec`、`MuxAudioInput`、`build_audio_mix_command`（`adelay` + `volume` + `aresample` + `amix=normalize=0` + `alimiter`）与多轨 `build_remux_command`（`-map` 多路 + `-metadata:s:a:i title=...`）；
  - `FfmpegEngine` 并行启停系统回环与麦克风录制，按各自 `t_audio0 - t_video0` 对齐首帧时间差后交由 `finalize_session` 一次性编码/混音并无损合流进所有区域视频。

### 验证结果
- 离屏渲染 `MainWindow` 视觉自检：双通道卡片、实时电平条、音量滑杆与刷新按钮布局整齐无溢出。
- 新增 `build_audio_mix_command` / 多轨 `build_remux_command` 单测，以及双音源 `mixed`（1 条 AAC）与 `separate`（2 条 AAC）真实 FFmpeg `ffprobe` 集成测试；`ruff` 0 报错，`pytest` **84/84 通过**。

---

## 2026-12-08 · 代码审查全量修复（4× P1、4× P2、1× P3）

### 做了什么
针对 `37cd5d8` 的深度代码审查报告，一次性修复全部 **9 个问题** 并逐条补齐自动化回归测试：

| 级别 | 问题 | 修复方式 |
|---|---|---|
| **P1-1** | 跨屏默认区域名均为 `区域1`，同秒写出同名 MKV 互相覆盖丢文件 | 引擎层新增 `deduplicate_output_stems()`（大小写无关去重，自动追加 `_2`/`_3`）；UI 层 `_on_overlay_confirmed()` 跨屏合并时同步对碰撞的默认区域名重新编号 |
| **P1-2** | 双音源同开时 `stop()` 误用 `if not tracks`，导致麦克风轨被跳过、WAV 滞留 | 改为显式判断 `has_override`，正常停录路径完整收集系统回环与麦克风两份 WAV 并清理临时文件 |
| **P1-3** | 封装加了 `-shortest`，短音轨会直接截断完整视频并删除原 MKV | 移除 `build_remux_command` 中的 `-shortest`，始终完整保留全部视频帧 |
| **P1-4** | 准备/探测期间点停止后 FFmpeg 仍会启动；连续停录并发封装；关窗截断保存 | `FfmpegEngine` 引入 `_lock`、`_cancel_requested`、`_start_done`、`_stop_in_progress` 序列化启停；`MainWindow` 增加 `_stopping` 幂等保护并在 `closeEvent` 中 `join` 等待保存线程结束 |
| **P2-1** | FFmpeg 非零异常退出时状态卡死在 `PREPARING`，界面不报错 | 新增 `_watch_process()` 守护线程监听非预期退出，自动释放录音器、切入 `ERROR` 并单次触发 `on_error` 回调 |
| **P2-2** | GDI 兼容模式多屏都用 `-i desktop` 无偏移，副屏误裁主屏位置 | `MonitorInfo` 增加 `phys_x`/`phys_y`（`monitors.py` 通过 Win32 `EnumDisplayMonitors` 读取真实虚拟桌面物理偏移），`gdigrab` 传入 `-offset_x`/`-offset_y`/`-video_size` |
| **P2-3** | 所有编码器满额时仍回落 `usable[-1]` 突破硬编并发上限 | 总并发容量不足时明确抛出可读 `RuntimeError`，不再静默超限拖垮录制 |
| **P2-4** | CI 使用 `uv pip install -e . pytest ruff --no-deps` 导致干净环境缺 `pluggy` | 拆为两步：正常安装 `pytest ruff platformdirs`，再 `--no-deps` 安装 `-e .` |
| **P3-1** | MP4 双音轨 `ffprobe` 均显示 `SoundHandler`，缺少可区分标题 | `build_remux_command` 同时写入 `title` 与 `handler_name` 元数据 |

### 验证结果
- 新增 9 项回归测试（含真实模拟双录音器停录、60 帧视频 + 0.5 秒短音轨不截断、探测中途取消启动、坏滤镜异常退出自动报错、`ffprobe` 校验 MP4 `handler_name` 等）。
- `ruff check src tests` 0 报错；全套 `pytest` **93/93 通过**；并在干净隔离临时虚拟环境中复跑 CI 命令验证 `clean_ci_exit=0`。

---

## 2026-12-08 · 二轮代码复审全量修复（3× P1、3× P2）

### 做了什么
针对 `9f1f195` 的二轮复审报告，彻底修复剩余 **6 个边界与竞态问题** 并逐条补齐自动化回归测试：

| 级别 | 问题 | 修复方式 |
|---|---|---|
| **P1-1** | ① 区域名为 `clip` 与 `clip_muxed` 在 MKV+音频封装时，`clip` 的临时输出 `clip_muxed.mkv` 覆盖第二个原片；② 关闭会话子文件夹并使用 `{name}` 模板时，重复录制会覆盖已有 MP4 | ① 引擎录制期改用唯一内部临时文件名 `._splitrec_tmp_<tag>_<i>.mkv`，并将目标最终路径 `final_paths` 显式传入 `finalize_session()`；封装阶段统一先写入唯一临时文件 `._splitrec_remux_<tag>_<i><ext>` 再原子 `replace()`，彻底隔离中间文件与用户文件名；② `deduplicate_output_stems()` 增加 `existing_stems` 参数，自动扫描目标目录已有视频文件避免覆盖旧成片 |
| **P1-2** | 启动线程尚未进入 `engine.start()` 前用户点停止，停止先返回并清掉引擎引用，随后 `start()` 清空取消标记仍继续启动 FFmpeg | `FfmpegEngine` 新增 `arm()` 方法，由 `MainWindow._begin_engine_session()` 在拉起 `_start_thread` 前同步调用；`stop()` 在锁内设置 `_cancel_requested`，`start()` 进入锁后若检测到已 `arm` 且被取消则直接中止返回，绝不启动 FFmpeg |
| **P1-3** | 封装超过 15 秒时 `closeEvent` 结束等待并直接退出 Qt，后台 `daemon` 保存线程被强杀导致部分区域停留在临时文件 | ① `_stop_thread` 改为非守护线程（`daemon=False`）；② `MainWindow` 新增 `_close_after_save` 状态，在录制中或封装中关窗时调用 `event.ignore()` 并提示“正在保存视频，完成后将自动退出…”，待 `_on_recording_finished` / `_on_engine_error` 完成后自动安全关窗；③ `stop_recording()` 先恢复显示主窗口再隐藏 `MiniBar`，防止保存期间触发 `lastWindowClosed` 提前退出事件循环 |
| **P2-1** | FFmpeg 异常退出进入 `ERROR` 后，CLI `record` 调用 `stop()` 得到空列表仍返回退出码 `0` 且无错误输出 | `FfmpegEngine.stop()` 在 `_proc is None` 且状态为 `ERROR` 时抛出带 `_first_error` 的 `RuntimeError`；`__main__.py:_cmd_record` 在 `wait_until_recording()` 失败时不再空等，捕获引擎错误或空输出并打印至 `stderr` 返回退出码 `1` |
| **P2-2** | CLI `_load_layout()` 读取布局 JSON 时丢弃 `phys_x`、`phys_y`，导致 `gdigrab` 副屏偏移归零 | `_parse_monitor()` 完整读取 `phys_x`/`phys_y`，`_load_layout()` 同步支持区域 `monitor_id`、`filename_template` 与多屏 `monitors` 映射 |
| **P2-3** | 移除 `-shortest` 后，长音轨（如 4s）与 2s/60 帧视频封装会把成片拉长到 4s，不满足“音画时长差 ≤ 1 帧”验收标准 | `postprocess.py` 新增 `_probe_video_duration()` 通过 `ffprobe` 读取权威视频时长，结合正负 `offset_sec` 计算 `(trim_start_sec, target_duration_sec, mux_offset_sec)`；`build_audio_encode_command` / `build_audio_mix_command` 通过 `-ss` / `atrim` + `apad` + `-t` 将音频严格对齐至视频时长，兼顾“短音轨不截帧”与“长音轨不拉长” |

### 验证结果
- 新增 9 项回归测试（覆盖 `clip` vs `clip_muxed` MKV+音频防覆盖、无子目录同名模板防覆盖、`arm()`+提前 `stop()` 引擎与离屏 GUI 竞态、慢保存期间关窗不提前退出、CLI 坏滤镜非零退出码、CLI `gdigrab` 负偏移 `phys_x=-640, phys_y=140`、2.0s 视频 + 4.0s 长音轨在 `mixed`/`separate` 下均保持 60 帧且时长误差 ≤ 0.05s）。
- `ruff check src tests` 0 报错；全套 `pytest` **102/102 通过**；干净隔离 CI 虚拟环境验证 `78/78` 核心单测通过（exit 0）。

---

## 2026-12-08 · 三轮复审修复（2× P1、1× P2：安全发布、并发防重名、按区域音画对齐）

### 做了什么
针对 `c953c61` 的三轮复审发现，按验收标准修复全部 **3 个问题** 并补齐自动化回归测试：

| 级别 | 问题 | 修复方式 |
|---|---|---|
| **P1-1** | 封装发布前先删除源 MKV，若发布阶段（如 `PermissionError`）失败会丢失原片且 `except` 还会清掉已完成的封装临时件 | 严格改为「写入并校验封装临时件 → 发布成片 → 仅在发布成功后清理该区域源 MKV」；发布失败时保留未发布的源 MKV、已完成校验的封装临时件与原始 WAV，并在异常信息中完整列出所有可恢复文件路径 |
| **P1-2** | 并发会话在各自 `start()` 时可能选出同名目标路径，发布阶段 `replace()` 会覆盖先落盘的视频 | 同目录发布改用 `_publish_unique()` 调用 `os.rename()`（Windows 目标已存在时原子抛出 `FileExistsError`），自动依次重试 `_2`、`_3` 等后缀并返回实际落盘路径给 GUI 与 CLI；同秒同目录 `ffmpeg.log` 也同步防碰撞 |
| **P2-1** | 仅探测首个 MKV 时长且缺失 `ffprobe` 时会回退为不裁剪；多区域时长不同或带正/负音轨偏移时可能产生时长偏差 | 分别对每个区域 MKV 探测时长：优先 `ffprobe`，缺失或失败时回退使用现有 `ffmpeg -map 0:v:0 -f null -progress pipe:1 -` 读取 `progress=end` 对应的 `out_time_us`；按音轨正/负偏移在编码/混音阶段直接裁前段（`-ss`）或补前置静音（`adelay`），再以 `apad` + `-t` 精确对齐至该区域视频时长，并按区域时长缓存复用相同 AAC；若两种探测均失败，保留所有源 MKV 与 WAV 并报出具体原因 |

### 验证结果
- 新增 5 项回归测试：注入 `PermissionError` 验证原 MKV（60 帧可读）、已完成封装临时件（60 帧+音频）与 WAV 均保留且路径写入错误消息；双会话并发选中同名 `clip.mp4` 依次停录分别落盘 `clip.mp4` 与 `clip_2.mp4` 且分辨率内容各自正确；无 `ffprobe` 回退下 2 秒与 1 秒区域共用 4 秒长音轨分别产出 2 秒/60 帧与 1 秒/30 帧且相同 1 秒区域复用同一份 AAC；双探测均失败时保留原片与 WAV 并报告双路原因。
- `ruff check src tests` 0 报错；全套 `pytest` **107/107 通过**；干净隔离 CI 虚拟环境验证 **79/79** 核心单测通过（exit 0）。

---

## 当前状态与待办

- **已完成**：M0 骨架与原型、M1 多屏/双音源录制引擎与 CLI、M2 截图式框选遮罩、M3 极简主窗口与 5 标签全面高级设置、M4 开录闪亮红框/迷你条/防录入自身/全局热键、混合 DPI 跨屏修复、双通道音频混音与独立多轨、三轮代码审查全部 18 项 P1–P3 问题修复（**107/107 自动化测试通过**）。
- **后续计划**：
  - M5 增强：录制暂停/继续（分段无损拼接）、悬停吸附窗口边缘、整屏同步输出开关、录制中途跟随默认音频设备切换；
  - M6 开源发布：锁定发布用稳定版 GPL FFmpeg（`ffmpeg.lock.json`）、打包（PyInstaller/Nuitka + Inno Setup 安装包与便携版 zip）、完善中英 README / 截图 GIF / Release 源码合规附件。
