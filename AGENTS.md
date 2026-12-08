# SplitRec Agent Rules

Read [TASKBOOK.md](TASKBOOK.md) for product scope, architecture, and milestones.
Use the installed global skills `ffmpeg-screen-capture` and `pyside6-desktop` whenever working on
recording pipelines or Qt UI/DPI/Windows integration.

## Hard Rules

1. **Physical pixels only across layers**: All `Region` coordinates are physical pixels relative to
   the selected monitor's top-left, with even `width` and `height`. Convert to/from Qt logical
   coordinates strictly inside `src/splitrec/ui/`.
2. **Strict layer isolation**:
   - `src/splitrec/core/` MUST NOT import `PySide6`, `ctypes.windll`, or any OS-specific module.
   - OS-specific code MUST live under `src/splitrec/platform/<os>/` and implement interfaces from
     `src/splitrec/platform/base.py`.
3. **Single FFmpeg command builder**: Every FFmpeg argv list MUST be constructed in
   `src/splitrec/core/ffmpeg_cmd.py` as a `list[str]` (never shell strings) and covered by unit tests.
4. **No hard dependency on `libx264`**: Encoder selection comes from runtime probing so both GPL
   and LGPL FFmpeg builds work.
5. **UI testability**: Every interactive Qt widget MUST set a stable `objectName` (and
   `accessibleName` for icon-only buttons).
6. **Verify before finishing**: Run `uv run ruff check .` and `uv run pytest` after changes. Any
   change to capture/encoding pipelines should be checked with `verify_outputs.py`.
7. **License hygiene**: Project license is `GPL-3.0-or-later`. Whenever adding a third-party
   dependency, verify GPL-3.0 compatibility and update `THIRD_PARTY_NOTICES.md`.
8. **Keep `DEVLOG.md` updated**: After every milestone or meaningful bugfix, append a concise entry
   to `DEVLOG.md` recording what changed, how it was implemented, pitfalls hit, and verification results.
