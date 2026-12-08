"""5-level quality selector + comprehensive 5-tab Advanced Settings panel."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from splitrec.core.estimate import estimate_mb_per_minute
from splitrec.core.models import QualityLevel, RecordingProfile, Region
from splitrec.core.presets import effective_fps, get_preset
from splitrec.ui.theme import make_icon
from splitrec.ui.widgets import ToggleSwitch


class QualityPanel(QWidget):
    """Simple 1..5 quality preset bar with collapsible comprehensive Advanced Settings."""

    profile_changed = Signal(object)  # RecordingProfile
    save_custom_preset_requested = Signal(object)  # RecordingProfile

    def __init__(
        self,
        profile: RecordingProfile | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("quality_panel")
        self._profile = profile or RecordingProfile()
        self._regions: list[Region] = []
        self._syncing = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        # Header row: label + custom tag + Advanced toggle
        head = QHBoxLayout()
        head.setSpacing(8)
        lbl = QLabel("画质预设", self)
        lbl.setProperty("role", "secondary")
        head.addWidget(lbl)

        self._custom_tag = QLabel("自定义", self)
        self._custom_tag.setObjectName("custom_tag")
        self._custom_tag.setProperty("role", "custom_tag")
        self._custom_tag.setVisible(False)
        head.addWidget(self._custom_tag)
        head.addStretch()

        self._adv_toggle = QPushButton("高级设置", self)
        self._adv_toggle.setObjectName("advanced_toggle_btn")
        self._adv_toggle.setProperty("variant", "ghost")
        self._adv_toggle.setCheckable(True)
        self._adv_toggle.setIcon(make_icon("chevron", "#A0A0A8", 14))
        self._adv_toggle.toggled.connect(self._toggle_advanced)
        head.addWidget(self._adv_toggle)
        root.addLayout(head)

        # Segmented 1..5 quality buttons
        seg_row = QHBoxLayout()
        seg_row.setSpacing(0)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._level_btns: dict[QualityLevel, QPushButton] = {}
        for lvl in QualityLevel:
            btn = QPushButton(str(int(lvl)), self)
            btn.setObjectName(f"quality_{int(lvl)}")
            btn.setCheckable(True)
            if lvl == QualityLevel.SMALL:
                seg = "first"
            elif lvl == QualityLevel.MAX:
                seg = "last"
            else:
                seg = "mid"
            btn.setProperty("segment", seg)
            self._group.addButton(btn, int(lvl))
            seg_row.addWidget(btn)
            self._level_btns[lvl] = btn
        self._group.idClicked.connect(self._on_level_clicked)
        root.addLayout(seg_row)

        # Hint & size estimate line
        hint_row = QHBoxLayout()
        self._hint_lbl = QLabel("", self)
        self._hint_lbl.setObjectName("quality_hint")
        self._hint_lbl.setProperty("role", "secondary")
        self._est_lbl = QLabel("", self)
        self._est_lbl.setObjectName("quality_estimate")
        self._est_lbl.setProperty("role", "mono")
        hint_row.addWidget(self._hint_lbl)
        hint_row.addStretch()
        hint_row.addWidget(self._est_lbl)
        root.addLayout(hint_row)

        # Collapsible 5-tab Advanced Settings
        self._adv_container = QFrame(self)
        self._adv_container.setObjectName("advanced_panel")
        self._adv_container.setProperty("role", "card")
        self._adv_container.setVisible(False)
        adv_lay = QVBoxLayout(self._adv_container)
        adv_lay.setContentsMargins(0, 0, 0, 8)
        adv_lay.setSpacing(8)

        self._tabs = QTabWidget(self._adv_container)
        self._tabs.setObjectName("advanced_tabs")
        self._tabs.setFixedHeight(228)
        self._tabs.addTab(self._build_video_tab(), "视频编码")
        self._tabs.addTab(self._build_rate_tab(), "码率控制")
        self._tabs.addTab(self._build_frame_tab(), "画面采集")
        self._tabs.addTab(self._build_audio_tab(), "音频")
        self._tabs.addTab(self._build_file_tab(), "输出文件")
        adv_lay.addWidget(self._tabs)

        foot = QHBoxLayout()
        foot.setContentsMargins(10, 0, 10, 0)
        self._adv_status = QLabel("", self._adv_container)
        self._adv_status.setObjectName("advanced_status")
        self._adv_status.setProperty("role", "muted")
        foot.addWidget(self._adv_status)
        foot.addStretch()

        self._btn_reset = QPushButton("恢复为预设", self._adv_container)
        self._btn_reset.setObjectName("advanced_reset_btn")
        self._btn_reset.clicked.connect(self._reset_to_preset)
        foot.addWidget(self._btn_reset)

        self._btn_save_preset = QPushButton("另存为预设", self._adv_container)
        self._btn_save_preset.setObjectName("advanced_save_preset_btn")
        self._btn_save_preset.clicked.connect(
            lambda: self.save_custom_preset_requested.emit(self._profile)
        )
        foot.addWidget(self._btn_save_preset)
        adv_lay.addLayout(foot)
        root.addWidget(self._adv_container)

        # Prevent long QComboBox items from expanding the scroll area horizontally
        for cmb in self._adv_container.findChildren(QComboBox):
            cmb.setSizeAdjustPolicy(
                QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
            )
            cmb.setMinimumContentsLength(10)

        self.set_profile(self._profile)

    # ---- Advanced tabs ----
    def _build_video_tab(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        f.setContentsMargins(12, 10, 12, 10)
        f.setSpacing(8)

        self._cmb_encoder = QComboBox()
        self._cmb_encoder.setObjectName("adv_encoder")
        for label, val in [
            ("自动（硬编优先）", "auto"),
            ("NVIDIA NVENC（硬编）", "nvenc"),
            ("Intel QSV（核显硬编）", "qsv"),
            ("AMD AMF（硬编）", "amf"),
            ("libx264（CPU 软编）", "x264"),
            ("libx265（CPU HEVC）", "x265"),
            ("SVT-AV1（CPU AV1）", "svtav1"),
            ("OpenH264（LGPL 兜底）", "openh264"),
        ]:
            self._cmb_encoder.addItem(label, val)
        self._cmb_encoder.currentIndexChanged.connect(self._on_adv_edited)
        f.addRow("编码器", self._cmb_encoder)

        self._cmb_codec = QComboBox()
        self._cmb_codec.setObjectName("adv_codec")
        for label, val in [("H.264 / AVC", "h264"), ("H.265 / HEVC", "hevc"), ("AV1", "av1")]:
            self._cmb_codec.addItem(label, val)
        self._cmb_codec.currentIndexChanged.connect(self._on_adv_edited)
        f.addRow("编码格式", self._cmb_codec)

        fps_box = QHBoxLayout()
        self._cmb_fps = QComboBox()
        self._cmb_fps.setObjectName("adv_fps")
        for v in [15, 24, 30, 48, 60]:
            self._cmb_fps.addItem(f"{v} fps", v)
        self._cmb_fps.addItem("自定义…", -1)
        self._cmb_fps.currentIndexChanged.connect(self._on_fps_combo)
        self._spn_fps = QSpinBox()
        self._spn_fps.setObjectName("adv_fps_custom")
        self._spn_fps.setRange(1, 240)
        self._spn_fps.setValue(60)
        self._spn_fps.setVisible(False)
        self._spn_fps.valueChanged.connect(self._on_adv_edited)
        fps_box.addWidget(self._cmb_fps, 1)
        fps_box.addWidget(self._spn_fps)
        f.addRow("帧率", fps_box)

        self._cmb_speed = QComboBox()
        self._cmb_speed.setObjectName("adv_speed_preset")
        for label, val in [
            ("最快（低占用）", "fastest"),
            ("较快（p3 / veryfast）", "fast"),
            ("均衡（p5 / faster）", "balanced"),
            ("高质量（p6 / fast）", "quality"),
            ("极高画质（p7 / medium）", "best"),
        ]:
            self._cmb_speed.addItem(label, val)
        self._cmb_speed.currentIndexChanged.connect(self._on_adv_edited)
        f.addRow("速度预设", self._cmb_speed)

        self._spn_kf = QSpinBox()
        self._spn_kf.setObjectName("adv_keyframe")
        self._spn_kf.setRange(1, 10)
        self._spn_kf.setSuffix(" 秒")
        self._spn_kf.valueChanged.connect(self._on_adv_edited)
        f.addRow("关键帧间隔", self._spn_kf)
        return w

    def _build_rate_tab(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        f.setContentsMargins(12, 10, 12, 10)
        f.setSpacing(8)

        self._cmb_rc = QComboBox()
        self._cmb_rc.setObjectName("adv_rate_control")
        for label, val in [
            ("质量恒定（CRF/CQ，推荐）", "cq"),
            ("平均码率（VBR）", "vbr"),
            ("固定码率（CBR）", "cbr"),
        ]:
            self._cmb_rc.addItem(label, val)
        self._cmb_rc.currentIndexChanged.connect(self._on_rc_changed)
        f.addRow("控制模式", self._cmb_rc)

        self._cq_wrap = QWidget()
        cq_lay = QHBoxLayout(self._cq_wrap)
        cq_lay.setContentsMargins(0, 0, 0, 0)
        self._sld_cq = QSlider(Qt.Orientation.Horizontal)
        self._sld_cq.setObjectName("adv_cq_slider")
        self._sld_cq.setRange(0, 51)
        self._lbl_cq_val = QLabel("23")
        self._lbl_cq_val.setProperty("role", "mono")
        self._lbl_cq_val.setFixedWidth(26)
        self._sld_cq.valueChanged.connect(self._on_cq_changed)
        cq_lay.addWidget(self._sld_cq, 1)
        cq_lay.addWidget(self._lbl_cq_val)
        self._lbl_cq_row = QLabel("质量值 CQ")
        f.addRow(self._lbl_cq_row, self._cq_wrap)

        self._spn_br = QSpinBox()
        self._spn_br.setObjectName("adv_bitrate")
        self._spn_br.setRange(500, 100000)
        self._spn_br.setSingleStep(500)
        self._spn_br.setSuffix(" kbps")
        self._spn_br.valueChanged.connect(self._on_adv_edited)
        self._lbl_br_row = QLabel("目标码率")
        f.addRow(self._lbl_br_row, self._spn_br)

        self._spn_maxbr = QSpinBox()
        self._spn_maxbr.setObjectName("adv_max_bitrate")
        self._spn_maxbr.setRange(0, 150000)
        self._spn_maxbr.setSingleStep(500)
        self._spn_maxbr.setSuffix(" kbps")
        self._spn_maxbr.setSpecialValueText("不限")
        self._spn_maxbr.valueChanged.connect(self._on_adv_edited)
        self._lbl_maxbr_row = QLabel("最大码率")
        f.addRow(self._lbl_maxbr_row, self._spn_maxbr)

        self._cmb_fpsmode = QComboBox()
        self._cmb_fpsmode.setObjectName("adv_fps_mode")
        self._cmb_fpsmode.addItem("恒定帧率 CFR（剪辑友好）", "cfr")
        self._cmb_fpsmode.addItem("可变帧率 VFR", "vfr")
        self._cmb_fpsmode.currentIndexChanged.connect(self._on_adv_edited)
        f.addRow("帧率同步", self._cmb_fpsmode)
        return w

    def _build_frame_tab(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        f.setContentsMargins(12, 10, 12, 10)
        f.setSpacing(8)

        self._cmb_scale = QComboBox()
        self._cmb_scale.setObjectName("adv_scale")
        for label, val in [("原始分辨率（100%）", 100), ("75%", 75), ("50%", 50)]:
            self._cmb_scale.addItem(label, val)
        self._cmb_scale.currentIndexChanged.connect(self._on_adv_edited)
        f.addRow("输出缩放", self._cmb_scale)

        self._cmb_pix = QComboBox()
        self._cmb_pix.setObjectName("adv_pix_fmt")
        self._cmb_pix.addItem("yuv420p（通用兼容）", "yuv420p")
        self._cmb_pix.addItem("yuv444p（文字锐利）", "yuv444p")
        self._cmb_pix.currentIndexChanged.connect(self._on_adv_edited)
        f.addRow("像素格式", self._cmb_pix)

        self._cmb_backend = QComboBox()
        self._cmb_backend.setObjectName("adv_capture_backend")
        self._cmb_backend.addItem("DXGI 桌面复制（ddagrab，推荐）", "ddagrab")
        self._cmb_backend.addItem("Windows Graphics Capture（gfxcapture）", "gfxcapture")
        self._cmb_backend.addItem("GDI 兼容模式（gdigrab）", "gdigrab")
        self._cmb_backend.currentIndexChanged.connect(self._on_adv_edited)
        f.addRow("采集方式", self._cmb_backend)

        self._chk_mouse = ToggleSwitch(True)
        self._chk_mouse.setObjectName("adv_draw_mouse")
        self._chk_mouse.setAccessibleName("录制鼠标指针")
        self._chk_mouse.toggled.connect(self._on_adv_edited)
        f.addRow("录制鼠标指针", self._chk_mouse)

        self._chk_flash = ToggleSwitch(True)
        self._chk_flash.setObjectName("adv_flash_border")
        self._chk_flash.setAccessibleName("开录红框闪亮")
        self._chk_flash.toggled.connect(self._on_adv_edited)
        f.addRow("开录红框闪亮", self._chk_flash)

        self._spn_countdown = QSpinBox()
        self._spn_countdown.setObjectName("adv_countdown")
        self._spn_countdown.setRange(0, 10)
        self._spn_countdown.setSuffix(" 秒")
        self._spn_countdown.setSpecialValueText("无倒计时")
        self._spn_countdown.valueChanged.connect(self._on_adv_edited)
        f.addRow("开录倒计时", self._spn_countdown)
        return w

    def _build_audio_tab(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        f.setContentsMargins(12, 10, 12, 10)
        f.setSpacing(8)

        self._cmb_track_mode = QComboBox()
        self._cmb_track_mode.setObjectName("adv_audio_track_mode")
        self._cmb_track_mode.addItem("混音为单条音轨（通用推荐）", "mixed")
        self._cmb_track_mode.addItem("保存为独立多音轨（便于剪辑）", "separate")
        self._cmb_track_mode.currentIndexChanged.connect(self._on_adv_edited)
        f.addRow("多音源输出", self._cmb_track_mode)

        self._cmb_asr = QComboBox()
        self._cmb_asr.setObjectName("adv_audio_rate")
        self._cmb_asr.addItem("48000 Hz（推荐）", 48000)
        self._cmb_asr.addItem("44100 Hz", 44100)
        self._cmb_asr.currentIndexChanged.connect(self._on_adv_edited)
        f.addRow("采样率", self._cmb_asr)

        self._cmb_ach = QComboBox()
        self._cmb_ach.setObjectName("adv_audio_channels")
        self._cmb_ach.addItem("立体声（2 ch）", 2)
        self._cmb_ach.addItem("单声道（1 ch）", 1)
        self._cmb_ach.currentIndexChanged.connect(self._on_adv_edited)
        f.addRow("声道", self._cmb_ach)

        self._cmb_abr = QComboBox()
        self._cmb_abr.setObjectName("adv_audio_bitrate")
        for kbps in (128, 192, 256, 320):
            self._cmb_abr.addItem(f"{kbps} kbps", kbps)
        self._cmb_abr.currentIndexChanged.connect(self._on_adv_edited)
        f.addRow("AAC 码率", self._cmb_abr)
        return w

    def _build_file_tab(self) -> QWidget:
        w = QWidget()
        f = QFormLayout(w)
        f.setContentsMargins(12, 10, 12, 10)
        f.setSpacing(8)

        self._cmb_cont = QComboBox()
        self._cmb_cont.setObjectName("adv_container")
        self._cmb_cont.addItem("MP4（先录 MKV，停录秒转防损坏）", "mp4")
        self._cmb_cont.addItem("MKV（直接保留）", "mkv")
        self._cmb_cont.addItem("MOV", "mov")
        self._cmb_cont.currentIndexChanged.connect(self._on_adv_edited)
        f.addRow("封装容器", self._cmb_cont)

        self._edt_tpl = QLineEdit()
        self._edt_tpl.setObjectName("adv_filename_template")
        self._edt_tpl.textEdited.connect(self._on_adv_edited)
        f.addRow("文件名模板", self._edt_tpl)

        self._chk_subfolder = ToggleSwitch(True)
        self._chk_subfolder.setObjectName("adv_subfolder")
        self._chk_subfolder.setAccessibleName("每次录制新建独立子文件夹")
        self._chk_subfolder.toggled.connect(self._on_adv_edited)
        f.addRow("独立子文件夹", self._chk_subfolder)

        self._spn_disk = QSpinBox()
        self._spn_disk.setObjectName("adv_min_disk_gb")
        self._spn_disk.setRange(0, 100)
        self._spn_disk.setSuffix(" GB")
        self._spn_disk.setSpecialValueText("关闭保护")
        self._spn_disk.valueChanged.connect(self._on_adv_edited)
        f.addRow("剩余空间警戒", self._spn_disk)
        return w

    # ---- public API ----
    def set_regions(self, regions: list[Region]) -> None:
        self._regions = list(regions)
        self._refresh_summary()

    def profile(self) -> RecordingProfile:
        return self._profile

    def set_profile(self, profile: RecordingProfile) -> None:
        self._syncing = True
        self._profile = profile
        preset = get_preset(profile.level)

        self._level_btns[profile.level].setChecked(True)
        self._set_combo(self._cmb_encoder, profile.encoder)
        self._set_combo(self._cmb_codec, profile.codec)

        fps = effective_fps(profile)
        fps_idx = self._cmb_fps.findData(fps)
        if fps_idx >= 0:
            self._cmb_fps.setCurrentIndex(fps_idx)
            self._spn_fps.setVisible(False)
        else:
            self._cmb_fps.setCurrentIndex(self._cmb_fps.findData(-1))
            self._spn_fps.setValue(fps)
            self._spn_fps.setVisible(True)

        self._set_combo(self._cmb_speed, profile.encoder_preset or preset.speed_tier)
        self._spn_kf.setValue(profile.keyframe_interval_sec)

        self._set_combo(self._cmb_rc, profile.rate_control)
        cq = profile.quality_value if profile.quality_value is not None else preset.x264_crf
        self._sld_cq.setValue(cq)
        self._lbl_cq_val.setText(str(cq))
        self._spn_br.setValue(profile.bitrate_kbps or 6000)
        self._spn_maxbr.setValue(profile.max_bitrate_kbps or 0)
        self._set_combo(self._cmb_fpsmode, profile.fps_mode)
        self._update_rc_visibility()

        self._set_combo(self._cmb_scale, profile.output_scale_percent)
        self._set_combo(self._cmb_pix, profile.pix_fmt)
        self._set_combo(self._cmb_backend, profile.capture_backend)
        self._chk_mouse.setChecked(profile.draw_mouse)
        self._chk_flash.setChecked(profile.flash_border_on_start)
        self._spn_countdown.setValue(profile.countdown_seconds)

        self._set_combo(self._cmb_track_mode, profile.audio_track_mode)
        self._set_combo(self._cmb_asr, profile.audio_sample_rate)
        self._set_combo(self._cmb_ach, profile.audio_channels)
        self._set_combo(self._cmb_abr, profile.audio_bitrate_kbps)

        self._set_combo(self._cmb_cont, profile.container)
        self._edt_tpl.setText(profile.filename_template)
        self._chk_subfolder.setChecked(profile.create_session_subfolder)
        self._spn_disk.setValue(int(profile.min_free_disk_gb))

        self._syncing = False
        self._refresh_summary()

    @staticmethod
    def _set_combo(combo: QComboBox, value: object) -> None:
        idx = combo.findData(value)
        if idx >= 0:
            combo.setCurrentIndex(idx)

    def _toggle_advanced(self, checked: bool) -> None:
        self._adv_container.setVisible(checked)

    def _update_rc_visibility(self) -> None:
        rc = self._cmb_rc.currentData()
        is_cq = rc == "cq"
        is_vbr = rc == "vbr"
        self._lbl_cq_row.setVisible(is_cq)
        self._cq_wrap.setVisible(is_cq)
        self._lbl_br_row.setVisible(not is_cq)
        self._spn_br.setVisible(not is_cq)
        self._lbl_maxbr_row.setVisible(is_vbr)
        self._spn_maxbr.setVisible(is_vbr)

    def _on_level_clicked(self, level_id: int) -> None:
        lvl = QualityLevel(level_id)
        # Keep non-quality preferences (audio switch, output template, flash border)
        p = self._profile
        self._profile = RecordingProfile(
            level=lvl,
            is_custom=False,
            draw_mouse=p.draw_mouse,
            flash_border_on_start=p.flash_border_on_start,
            countdown_seconds=p.countdown_seconds,
            record_system_audio=p.record_system_audio,
            audio_device=p.audio_device,
            system_audio_volume=p.system_audio_volume,
            record_mic_audio=p.record_mic_audio,
            mic_device=p.mic_device,
            mic_volume=p.mic_volume,
            audio_track_mode=p.audio_track_mode,
            audio_sample_rate=p.audio_sample_rate,
            audio_channels=p.audio_channels,
            audio_bitrate_kbps=p.audio_bitrate_kbps,
            container=p.container,
            filename_template=p.filename_template,
            create_session_subfolder=p.create_session_subfolder,
            min_free_disk_gb=p.min_free_disk_gb,
        )
        self.set_profile(self._profile)
        self.profile_changed.emit(self._profile)

    def _reset_to_preset(self) -> None:
        self._on_level_clicked(int(self._profile.level))

    def _on_rc_changed(self) -> None:
        self._update_rc_visibility()
        self._on_adv_edited()

    def _on_fps_combo(self) -> None:
        self._spn_fps.setVisible(self._cmb_fps.currentData() == -1)
        self._on_adv_edited()

    def _on_cq_changed(self, value: int) -> None:
        self._lbl_cq_val.setText(str(value))
        self._on_adv_edited()

    def _on_adv_edited(self) -> None:
        if self._syncing:
            return
        fps_data = self._cmb_fps.currentData()
        fps_val = self._spn_fps.value() if fps_data == -1 else int(fps_data)
        rc = str(self._cmb_rc.currentData())

        self._profile = RecordingProfile(
            level=self._profile.level,
            is_custom=True,
            encoder=str(self._cmb_encoder.currentData()),
            codec=str(self._cmb_codec.currentData()),
            fps=fps_val,
            encoder_preset=str(self._cmb_speed.currentData()),
            keyframe_interval_sec=self._spn_kf.value(),
            rate_control=rc,
            quality_value=self._sld_cq.value() if rc == "cq" else None,
            bitrate_kbps=self._spn_br.value() if rc != "cq" else None,
            max_bitrate_kbps=(
                self._spn_maxbr.value() if (rc == "vbr" and self._spn_maxbr.value() > 0) else None
            ),
            fps_mode=str(self._cmb_fpsmode.currentData()),
            output_scale_percent=int(self._cmb_scale.currentData()),
            pix_fmt=str(self._cmb_pix.currentData()),
            capture_backend=str(self._cmb_backend.currentData()),
            draw_mouse=self._chk_mouse.isChecked(),
            flash_border_on_start=self._chk_flash.isChecked(),
            countdown_seconds=self._spn_countdown.value(),
            record_system_audio=self._profile.record_system_audio,
            audio_device=self._profile.audio_device,
            system_audio_volume=self._profile.system_audio_volume,
            record_mic_audio=self._profile.record_mic_audio,
            mic_device=self._profile.mic_device,
            mic_volume=self._profile.mic_volume,
            audio_track_mode=str(self._cmb_track_mode.currentData()),
            audio_sample_rate=int(self._cmb_asr.currentData()),
            audio_channels=int(self._cmb_ach.currentData()),
            audio_bitrate_kbps=int(self._cmb_abr.currentData()),
            container=str(self._cmb_cont.currentData()),
            filename_template=self._edt_tpl.text().strip() or "{date}_{time}_{name}",
            create_session_subfolder=self._chk_subfolder.isChecked(),
            min_free_disk_gb=float(self._spn_disk.value()),
        )
        self._refresh_summary()
        self.profile_changed.emit(self._profile)

    def _refresh_summary(self) -> None:
        preset = get_preset(self._profile.level)
        fps = effective_fps(self._profile)
        if self._profile.is_custom:
            self._hint_lbl.setText(f"自定义 · {fps}fps · {self._profile.codec.upper()}")
            self._adv_status.setText("已修改高级参数（自定义）")
        else:
            self._hint_lbl.setText(f"{preset.name} · {preset.fps}fps · {preset.description}")
            self._adv_status.setText(f"当前使用预设 #{int(preset.level)}（{preset.name}）")

        self._custom_tag.setVisible(self._profile.is_custom)
        for btn in self._level_btns.values():
            btn.setProperty("custom_dim", "true" if self._profile.is_custom else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

        mb = estimate_mb_per_minute(self._regions, self._profile)
        if mb <= 0:
            self._est_lbl.setText("—")
        elif mb < 10:
            self._est_lbl.setText(f"约 {mb:.1f} MB/分钟")
        else:
            self._est_lbl.setText(f"约 {round(mb)} MB/分钟")
