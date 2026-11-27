# Sculpt: Alt+LMB Invert (Sculpt Only)

In Sculpt Mode, Blender's *Emulate 3 Button Mouse* preference steals `Alt+LMB`:
instead of inverting the brush (subtract vs. add), you get a middle-mouse
pan/orbit. This add-on temporarily turns that preference off while you are in
Sculpt Mode, so `Alt+LMB` inverts the brush again, and puts your original
setting back as soon as you leave Sculpt Mode.

## Install

1. Download the `sculpt_alt_invert` folder (or a zip of it) from the repository.
2. Blender > **Preferences** > **Add-ons** > **Install from Disk** and pick the
   zip, or copy the folder into your Blender `scripts/addons` directory.
3. Enable **Sculpt: Alt+LMB Invert (Sculpt Only)** in the add-on list.

## Usage

1. Select a mesh and enter Sculpt Mode (`Ctrl+Tab`).
2. Open the 3D Viewport sidebar (`N`) and go to the **Tool** tab; the panel
   **Alt+LMB Invert (Sculpt only)** appears only in Sculpt Mode.
3. With **Autoswitch: On** (default) the add-on disables *Emulate 3 Button
   Mouse* for as long as you stay in Sculpt Mode. The panel shows the live
   state of that preference underneath the toggle.
4. Leave Sculpt Mode — your original preference is restored automatically.
5. Use **Autoswitch** to turn the feature off entirely (and immediately get
   your preference back) without disabling the add-on.

## Hotkeys

None. The add-on only toggles an existing Blender preference; every existing
Sculpt hotkey keeps working unchanged.

## Compatibility

- Blender 5.0 and newer (tested on 5.3).
- No external dependencies, no Python packages, no network access.

## Known limitations

- This add-on really does change the user preference
  `Preferences > Input > Emulate 3 Button Mouse`: it writes `False` on entering
  Sculpt Mode and writes your previous value back when you leave Sculpt Mode
  (or when the add-on is disabled/unregistered). If Blender crashes while you
  are in Sculpt Mode, that preference can be left off — set it back manually in
  Preferences if you notice missing `Alt+LMB` emulation outside Sculpt.
- Two Blender windows both in Sculpt Mode with different documents share the
  same preference, so the "original value" captured is the one seen when
  Sculpt Mode was entered first.
- It does not change any keymap; it only flips the preference that makes
  `Alt+LMB` act as middle mouse.
- Add-ons or scripts that read *Emulate 3 Button Mouse* while you are in Sculpt
  Mode will see `False`, because that is exactly what this add-on is doing.
