# Third-Party Notices

SplitRec is licensed under the GNU General Public License v3.0 or later (GPL-3.0-or-later).
It uses or bundles the following third-party components:

| Component | License | Purpose |
|---|---|---|
| [PySide6 (Qt for Python)](https://doc.qt.io/qtforpython-6/) | LGPL-3.0-only | Desktop GUI framework |
| [FFmpeg](https://ffmpeg.org/) (bundled at release time, not in git) | GPL-3.0-or-later (stable GPL build) | Screen capture, cropping, encoding, muxing |
| [platformdirs](https://github.com/tox-dev/platformdirs) | MIT | Cross-platform config and output paths |
| [PyAudioWPatch](https://github.com/s0d3s/PyAudioWPatch) | MIT | Windows WASAPI loopback system audio capture |
| [pywin32](https://github.com/mhammond/pywin32) | PSF-2.0 | Windows named pipe IPC (if live audio mux is selected) |

*Update this table whenever dependencies are added, removed, or changed.*
