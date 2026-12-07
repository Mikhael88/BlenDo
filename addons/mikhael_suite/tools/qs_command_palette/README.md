# QS Command Palette

Nuke/Fusion-style command palette opened directly at the mouse cursor with `Shift+Space`.
Type to fuzzy-search registered operators, add-ons/extensions, and 3D Viewport N-panel tabs,
with persistent frequency + recency history stored in Blender's user config directory.

## Install

Included in the **Mikhael Addons Suite** (recommended), or install standalone:

1. Download this folder (or `qs_command_palette.zip`).
2. In Blender: `Edit > Preferences > Add-ons > Install from Disk...` and pick the zip.
3. Enable **QS Command Palette**.

## Usage

1. Hover the 3D Viewport and press `Shift+Space`.
2. Start typing to fuzzy-search operators, add-ons, or N-sidebar tabs.
3. Use `Up` / `Down` arrows and `Enter` (or click a row) to execute:
   - **Operators**: invoked in the current context (context-invalid operators are dimmed).
   - **Add-ons**: enabled add-ons open their Preferences; disabled ones are enabled first.
   - **Panels**: opens the 3D Viewport sidebar and switches to that tab.
4. Click outside or press `Esc` / `RMB` to dismiss.

## Hotkeys

| Key | Context | Action |
|---|---|---|
| `Shift+Space` | `3D View` (`VIEW_3D`, `WINDOW`) | Open QS Command Palette (`qs.command_palette`) |
| `Up` / `Down` | Modal | Move active selection |
| `Enter` / `LMB` | Modal | Execute highlighted entry |
| `Esc` / `RMB` | Modal | Dismiss palette |

## Compatibility

- Blender 5.0+ (tested on Blender 5.3).
- No external dependencies.

## Known limitations

- `Shift+Space` overrides Blender's default `Shift+Space` tool-switching shortcut in the 3D View while enabled.
- History is saved in `CONFIG/qs_command_palette/history.json` (capped at 100 entries).
