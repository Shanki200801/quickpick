# QuickPick

A **clipboard history** and **emoji picker** for Linux (X11, GTK3), inspired by
[Raycast](https://www.raycast.com)'s Clipboard History and Emoji Picker on macOS.

![Emoji picker](docs/emoji-picker.png)

**Lightweight by design:** about **22 MB** while idle in the background, ~30 MB while open, and it frees
its window and caches 60 s after closing. The emoji grid is a single canvas (not thousands of widgets),
and emoji data loads only the first time you open the picker.

Want a full Raycast-style launcher (apps, files, calculator, extensions) instead of just these two
popups? Have a look at [Vicinae](https://github.com/vicinaehq/vicinae). QuickPick is the small option:
no launcher, no Node runtime, and auto-paste with no extra permissions.

| Hotkey | Opens |
|---|---|
| Super+V | Clipboard history — list + preview + details, filter by type, pin, delete |
| Ctrl+Alt+Space | Emoji picker — big grid, recents, categories, keyword search |

Both paste straight into the app you were typing in (Ctrl+Shift+V in terminals).

## Keys

Clipboard: type to filter · ↑↓ select · Enter paste · Shift+Enter copy only · Ctrl+P pin/unpin ·
Shift+Del delete · Tab cycle type filter (All / Text / Images / Links / Colors) · Esc close

Emoji: type to search ("lol", "party", "thanks"…) · arrows move · Enter paste · Shift+Enter copy ·
Tab cycle category · Esc close

## How it works

- Runs as one small background process (`quickpick daemon`, autostarted) so popups open instantly;
  the UI is only built on first use and released again after 60 s hidden.
- **CopyQ** captures and stores the clipboard (text, images, survives apps closing). QuickPick is
  only the UI, talking to CopyQ through `copyq eval`. It adds one CopyQ automatic command that
  stamps each new item with the time and source window (shown in the details pane).
- Emoji names/keywords come from IBus's emoji dictionaries; recents are shared with the
  Ulauncher emoji extension.
- Actions re-find items by content right before acting, so a new copy arriving while the
  window is open can't make you paste/delete the wrong item.

## Commands

    quickpick clipboard | emoji   # toggle a popup
    quickpick daemon              # start in background
    quickpick quit                # stop

## Install

```
sudo apt install copyq python3-gi gir1.2-gtk-3.0 gir1.2-ibus-1.0 python3-xlib fonts-noto-color-emoji
git clone https://github.com/Shanki200801/quickpick ~/quickpick
ln -s ~/quickpick/quickpick.py ~/.local/bin/quickpick
copyq &                 # clipboard capture (QuickPick reads from it)
quickpick daemon &      # add this to your autostart too
```

Then bind `quickpick clipboard` and `quickpick emoji` to hotkeys in your desktop's keyboard settings
(Cinnamon: Keyboard → Shortcuts → Custom). Optional: hide CopyQ's own UI with
`copyq config disable_tray true; copyq config hide_main_window true`.

## Credits

- **Design inspiration:** [Raycast](https://www.raycast.com) — the layout, list + preview pane, footer
  key hints and emoji grid are modelled on its Clipboard History and Emoji Picker. QuickPick is an
  independent project, not affiliated with or endorsed by Raycast, and contains none of its code or assets.
- **[CopyQ](https://github.com/hluk/CopyQ)** by Lukas Holecek (GPL-3.0) — does all clipboard capture
  and storage; QuickPick talks to it through its scripting CLI and doesn't bundle it.
- **[IBus](https://github.com/ibus/ibus)** (LGPL-2.1) — emoji dictionaries, built from
  **[Unicode CLDR](https://cldr.unicode.org)** annotations (Unicode License), provide emoji names and keywords.
- **[Noto Color Emoji](https://github.com/googlefonts/noto-emoji)** (OFL-1.1) — the emoji font.
- **[GTK](https://gtk.org) / [PyGObject](https://pygobject.gnome.org)** (LGPL-2.1) — the UI toolkit.
- **[python-xlib](https://github.com/python-xlib/python-xlib)** (LGPL-2.1) — sends the Ctrl+V for auto-paste.
- Icons are your desktop icon theme's standard symbolic icons; none are bundled.

## License

MIT — see [LICENSE](LICENSE). Applies to QuickPick's own code only; the projects above keep their own licenses.
