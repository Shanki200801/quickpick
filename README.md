# QuickPick

Raycast-style **clipboard history** and **emoji picker** for Linux (X11, GTK3).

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

- Runs as one background process (`quickpick daemon`, autostarted) so popups open instantly.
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

Requires: CopyQ, python3-gi (GTK 3), python3-xlib (auto-paste), IBus emoji dicts, Noto Color Emoji.
