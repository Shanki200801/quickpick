#!/usr/bin/env python3
"""QuickPick — Raycast-style clipboard history and emoji picker for Linux (X11, GTK3).

  quickpick clipboard   show / hide clipboard history   (bind to Super+V)
  quickpick emoji       show / hide the emoji picker    (bind to Ctrl+Alt+Space)
  quickpick daemon      start in the background (autostart) so popups open instantly
  quickpick quit        stop the background instance

Clipboard capture and storage is done by CopyQ (must be running); QuickPick is the UI.
"""
import datetime
import os
import sys
import threading
import time

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import clipboard_backend as clip  # noqa: E402
import emoji_data  # noqa: E402

PANEL_W, PANEL_H, SHADOW = 780, 500, 24
RELEASE_AFTER = 60   # seconds hidden before the window and caches are freed
COLS = 10
CLIP_FILTERS = [("all", "All Types"), ("text", "Text"), ("image", "Images"), ("link", "Links"),
                ("color", "Colors")]
KIND_ICON = {"text": "text-x-generic-symbolic", "image": "image-x-generic-symbolic",
             "link": "insert-link-symbolic", "color": "color-select-symbolic"}
KIND_NAME = {"text": "Text", "image": "Image", "link": "Link", "color": "Color"}


# --------------------------------------------------------------------------- helpers

def paste_into_focused(delay=0.15):
    """Fake Ctrl+V (Ctrl+Shift+V in terminals) into whatever window has focus."""
    def run():
        time.sleep(delay)
        try:
            import autopaste
            autopaste.main(0)
        except Exception as e:  # never crash the UI over a paste
            print("autopaste failed:", e, file=sys.stderr)
    threading.Thread(target=run, daemon=True).start()


def rel_time(ts):
    if not ts:
        return ""
    d = time.time() - ts
    if d < 60:
        return "now"
    if d < 3600:
        return f"{int(d // 60)}m"
    if d < 86400:
        return f"{int(d // 3600)}h"
    return f"{int(d // 86400)}d"


def day_group(ts):
    if not ts:
        return "Earlier"
    day = datetime.date.fromtimestamp(ts)
    today = datetime.date.today()
    if day == today:
        return "Today"
    if day == today - datetime.timedelta(days=1):
        return "Yesterday"
    return "Earlier"


def human_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def first_line(text, limit=80):
    for line in text.splitlines():
        if line.strip():
            line = line.strip()
            return line if len(line) <= limit else line[:limit - 1] + "…"
    return "(whitespace)"


def label(text, cls=None, xalign=0.0, ellipsize=False):
    lb = Gtk.Label(label=text, xalign=xalign)
    if cls:
        for c in cls.split():
            lb.get_style_context().add_class(c)
    if ellipsize:
        lb.set_ellipsize(Pango.EllipsizeMode.END)
    return lb


def add_class(widget, *classes):
    ctx = widget.get_style_context()
    for c in classes:
        ctx.add_class(c)
    return widget


def hint_bar(hints):
    box = Gtk.Box(spacing=6)
    for n, (name, key) in enumerate(hints):
        if n:
            box.pack_start(label("|", "qp-hint-sep"), False, False, 0)
        box.pack_start(label(name, "qp-hint"), False, False, 0)
        for k in key.split():
            box.pack_start(label(k, "qp-key", 0.5), False, False, 0)
    return box


# --------------------------------------------------------------------------- clipboard view

class ClipboardView:
    hints = [("Paste", "↵"), ("Copy", "⇧ ↵"), ("Pin", "Ctrl P"), ("Delete", "⇧ Del")]

    def __init__(self, app):
        self.app = app
        self.items, self.visible, self.filter = [], [], 0
        self.image_cache = {}

        self.widget = Gtk.Box()
        # left: list
        self.list = add_class(Gtk.ListBox(), "qp-list")
        self.list.set_selection_mode(Gtk.SelectionMode.BROWSE)
        self.list.set_header_func(None)
        self.list.connect("row-selected", self.on_selected)
        self.list.connect("row-activated", lambda *_: self.activate(paste=True))
        left = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        left.set_size_request(320, -1)
        left.add(self.list)
        self.left_scroll = left
        self.widget.pack_start(left, False, False, 0)

        # right: preview + info
        right = add_class(Gtk.Box(orientation=Gtk.Orientation.VERTICAL), "qp-preview")
        self.preview = Gtk.Stack(transition_type=Gtk.StackTransitionType.NONE)
        self.text_view = add_class(Gtk.TextView(editable=False, cursor_visible=False,
                                                wrap_mode=Gtk.WrapMode.WORD_CHAR), "qp-preview-text")
        sw = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        sw.add(self.text_view)
        self.preview.add_named(sw, "text")
        self.image = Gtk.Image()
        self.preview.add_named(self.image, "image")
        self.swatch = add_class(Gtk.DrawingArea(), "qp-color-swatch")
        self.swatch_rgba = Gdk.RGBA()
        self.swatch.connect("draw", self.draw_swatch)
        cbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        cbox.pack_start(self.swatch, True, True, 0)
        self.preview.add_named(cbox, "color")
        self.big = label("", "qp-big", 0.5)
        self.preview.add_named(self.big, "big")
        self.empty = label("", "qp-empty", 0.5)
        self.empty.set_line_wrap(True)
        self.preview.add_named(self.empty, "empty")
        right.pack_start(self.preview, True, True, 0)
        right.pack_start(add_class(Gtk.Box(), "qp-divider"), False, False, 0)
        self.info = add_class(Gtk.Grid(column_spacing=24, row_spacing=5), "qp-info")
        right.pack_start(self.info, False, False, 0)
        self.widget.pack_start(right, True, True, 0)

    # -- data
    def reload(self):
        self.items = clip.load()
        self.refresh()

    def filter_name(self):
        return CLIP_FILTERS[self.filter][1]

    def cycle_filter(self, step=1):
        self.filter = (self.filter + step) % len(CLIP_FILTERS)
        self.refresh()

    def refresh(self, keep_key=None):
        self.last_query = self.app.query()
        q = self.last_query.lower()
        kind = CLIP_FILTERS[self.filter][0]
        vis = [it for it in self.items
               if (kind == "all" or it["kind"] == kind)
               and (not q or q in it["text"].lower() or (it["img"] and q in "image picture screenshot"))]
        pinned = [it for it in vis if it["pinned"]]
        rest = [it for it in vis if not it["pinned"]]
        self.visible = []
        for row in self.list.get_children():
            self.list.remove(row)
        groups = [("Pinned", pinned)]
        prev = None
        for it in rest:
            # Items from before timestamps were recorded join the group above them.
            g = day_group(it["time"]) if it["time"] else (prev or "Earlier")
            prev = g
            if groups[-1][0] != g:
                groups.append((g, []))
            groups[-1][1].append(it)
        select_row = None
        for name, members in groups:
            if not members:
                continue
            sec = Gtk.ListBoxRow(selectable=False, activatable=False)
            add_class(sec, "qp-section")
            sec.add(label(name, "qp-section-label"))
            self.list.add(sec)
            for it in members:
                row = self.make_row(it)
                self.list.add(row)
                self.visible.append(it)
                if keep_key and it["key"] == keep_key:
                    select_row = row
        self.list.show_all()
        if not self.visible:
            self.show_empty("CopyQ isn't running — start it with  copyq &" if not clip.available()
                            else "Nothing copied yet" if not self.items else "No matches")
            return
        if select_row is None:
            select_row = next(r for r in self.list.get_children() if r.get_selectable())
        self.list.select_row(select_row)
        GLib.idle_add(self.scroll_to, select_row)

    def make_row(self, it):
        row = Gtk.ListBoxRow()
        row.item = it
        box = Gtk.Box(spacing=10)
        box.pack_start(add_class(Gtk.Image.new_from_icon_name(KIND_ICON[it["kind"]], Gtk.IconSize.MENU),
                                 "qp-row-icon"), False, False, 0)
        title = f"Image · {human_size(it['imgLen'])}" if it["kind"] == "image" else first_line(it["text"])
        box.pack_start(label(title, "qp-row-title", ellipsize=True), True, True, 0)
        if it["pinned"]:
            box.pack_end(add_class(Gtk.Image.new_from_icon_name("view-pin-symbolic", Gtk.IconSize.MENU),
                                   "qp-pin"), False, False, 0)
        if it["time"]:
            box.pack_end(label(rel_time(it["time"]), "qp-row-meta"), False, False, 0)
        row.add(box)
        return row

    def selected(self):
        row = self.list.get_selected_row()
        return getattr(row, "item", None) if row else None

    # -- preview
    def show_empty(self, msg):
        self.empty.set_text(msg)
        self.preview.set_visible_child_name("empty")
        for c in self.info.get_children():
            self.info.remove(c)

    def on_selected(self, _lb, row):
        it = getattr(row, "item", None) if row else None
        if not it:
            return
        info = [("Content type", KIND_NAME[it["kind"]])]
        if it["kind"] == "image":
            self.preview.set_visible_child_name("image")
            pb = self.load_image(it)
            self.image.set_from_pixbuf(pb)
            if pb is not None:
                w, h = self.image_cache[it["key"]][1]
                info.append(("Dimensions", f"{w} × {h}"))
            info.append(("Size", human_size(it["imgLen"])))
        else:
            text = it["text"]
            if it["kind"] == "color" and self.swatch_rgba.parse(text.strip()):
                self.preview.set_visible_child_name("color")
                self.swatch.queue_draw()
            elif 0 < len(text.strip()) <= 3:
                self.big.set_text(text.strip())
                self.preview.set_visible_child_name("big")
            else:
                self.text_view.get_buffer().set_text(text if len(text) < 20000 else text[:20000] + "\n…")
                self.preview.set_visible_child_name("text")
            info.append(("Characters", f"{it['len']:,}"))
            info.append(("Words", f"{len(text.split()):,}"))
        if it["app"]:
            info.insert(0, ("Source", it["app"]))
        if it["time"]:
            info.append(("Copied", datetime.datetime.fromtimestamp(it["time"]).strftime("%-d %b, %H:%M")))
        for c in self.info.get_children():
            self.info.remove(c)
        self.info.attach(label("Information", "qp-info-title"), 0, 0, 2, 1)
        for n, (k, v) in enumerate(info, 1):
            self.info.attach(label(k, "qp-info-key"), 0, n, 1, 1)
            val = label(v, "qp-info-val", ellipsize=True)
            val.set_hexpand(True)
            self.info.attach(val, 1, n, 1, 1)
        self.info.show_all()

    def load_image(self, it):
        if it["key"] not in self.image_cache:
            data = clip.image_bytes(it["key"], it["img"])
            pb = None
            if data:
                try:
                    loader = GdkPixbuf.PixbufLoader()
                    loader.write(data)
                    loader.close()
                    pb = loader.get_pixbuf()
                except GLib.Error:
                    pb = None
            self.image_cache[it["key"]] = (pb, (pb.get_width(), pb.get_height()) if pb else (0, 0))
        pb, (w, h) = self.image_cache[it["key"]]
        if not pb:
            return None
        maxw, maxh = PANEL_W - 320 - 40, PANEL_H - 230
        scale = min(maxw / w, maxh / h, 1.0)
        return pb.scale_simple(max(1, int(w * scale)), max(1, int(h * scale)), GdkPixbuf.InterpType.BILINEAR)

    def draw_swatch(self, area, cr):
        a = area.get_allocation()
        Gdk.cairo_set_source_rgba(cr, self.swatch_rgba)
        r = 10
        cr.new_sub_path()
        import math
        cr.arc(a.width - r, r, r, -math.pi / 2, 0)
        cr.arc(a.width - r, a.height - r, r, 0, math.pi / 2)
        cr.arc(r, a.height - r, r, math.pi / 2, math.pi)
        cr.arc(r, r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()
        cr.fill()

    # -- navigation / actions
    def move(self, step):
        rows = [r for r in self.list.get_children() if r.get_selectable()]
        if not rows:
            return
        cur = self.list.get_selected_row()
        i = rows.index(cur) if cur in rows else 0
        i = max(0, min(len(rows) - 1, i + step))
        self.list.select_row(rows[i])
        self.scroll_to(rows[i])

    def scroll_to(self, row):
        adj = self.left_scroll.get_vadjustment()
        a = row.get_allocation()
        if a.y < 0:
            return False
        if a.y < adj.get_value():
            adj.set_value(max(0, a.y - 30))
        elif a.y + a.height > adj.get_value() + adj.get_page_size():
            adj.set_value(a.y + a.height - adj.get_page_size() + 6)
        return False

    def activate(self, paste):
        it = self.selected()
        if not it:
            return
        if os.environ.get("QP_DEBUG"):
            print("activate", it["kind"], it["key"][:40], "filter", self.filter, "paste", paste, flush=True)
        self.app.hide()

        def go():
            if clip.activate(it["key"]) and paste:
                paste_into_focused()
            return False
        GLib.timeout_add(60, go)

    def delete(self):
        it = self.selected()
        if not it:
            return
        rows = [r for r in self.list.get_children() if r.get_selectable()]
        idx = rows.index(self.list.get_selected_row())
        nxt = rows[idx + 1].item["key"] if idx + 1 < len(rows) else (rows[idx - 1].item["key"] if idx else None)
        clip.remove(it["key"])
        self.items = clip.load()
        self.refresh(keep_key=nxt)

    def toggle_pin(self):
        it = self.selected()
        if not it:
            return
        clip.toggle_pin(it["key"])
        self.items = clip.load()
        self.refresh(keep_key=it["key"])

    def on_key(self, ev):
        k, st = ev.keyval, ev.state
        shift = st & Gdk.ModifierType.SHIFT_MASK
        ctrl = st & Gdk.ModifierType.CONTROL_MASK
        if k == Gdk.KEY_Down:
            self.move(1)
        elif k == Gdk.KEY_Up:
            self.move(-1)
        elif k == Gdk.KEY_Page_Down:
            self.move(8)
        elif k == Gdk.KEY_Page_Up:
            self.move(-8)
        elif k in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self.activate(paste=not shift)
        elif ctrl and k in (Gdk.KEY_p, Gdk.KEY_P):
            self.toggle_pin()
        elif shift and k == Gdk.KEY_Delete:
            self.delete()
        else:
            return False
        return True


# --------------------------------------------------------------------------- emoji view

class EmojiView:
    """Emoji grid drawn on ONE canvas (no per-emoji widgets) — only visible rows are painted."""
    hints = [("Paste", "↵"), ("Copy", "⇧ ↵")]
    CELL_H, HEADER_H, PAD_X, PAD_TOP = 56, 30, 12, 4

    def __init__(self, app):
        self.app = app
        self.emojis = emoji_data.load()          # loaded on first open only (see QuickPick.emoji_view)
        self.by_char = {e.char: e for e in self.emojis}
        self.categories = [c for c in emoji_data.CATEGORY_ORDER if any(e.category == c for e in self.emojis)]
        self.by_cat = {c: [e for e in self.emojis if e.category == c] for c in self.categories}
        self.filters = ["All Categories"] + self.categories
        self.filter = 0
        self.sections = []          # [(title, [Emoji])]
        self.cursor = None          # (section index, item index)
        self.rows = []              # layout cache: (y, kind, payload) built on resize/refresh

        self.canvas = Gtk.DrawingArea()
        self.canvas.set_can_focus(False)
        self.canvas.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.canvas.connect("draw", self.on_draw)
        self.canvas.connect("button-press-event", self.on_click)
        self.canvas.connect("size-allocate", lambda *_: self.relayout())
        self.scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.scroll.add(self.canvas)
        self.scroll.get_vadjustment().connect("value-changed", lambda *_: self.canvas.queue_draw())
        self.widget = self.scroll
        self.widget.show_all()

        self.emoji_font = Pango.FontDescription("Noto Color Emoji 23")
        self.header_font = Pango.FontDescription("Sans Bold 9.5")
        self.empty_font = Pango.FontDescription("Sans 11")

    def filter_name(self):
        return self.filters[self.filter]

    def cycle_filter(self, step=1):
        self.filter = (self.filter + step) % len(self.filters)
        self.refresh()

    # -- data / layout
    def refresh(self):
        q = self.last_query = self.app.query()
        if q:
            found = emoji_data.search(self.emojis, q)
            if self.filter:
                found = [e for e in found if e.category == self.filters[self.filter]]
            self.sections = [("Results", found)] if found else []
        else:
            secs = []
            if self.filter == 0:
                rec = [self.by_char[c] for c in emoji_data.recents() if c in self.by_char][:COLS * 2]
                if rec:
                    secs.append(("Recently Used", rec))
                cats = self.categories
            else:
                cats = [self.filters[self.filter]]
            self.sections = secs + [(c, self.by_cat[c]) for c in cats]
        self.scroll.get_vadjustment().set_value(0)
        self.relayout()
        self.set_cursor((0, 0) if self.sections else None)

    def cell_w(self):
        return max(1, (self.canvas.get_allocated_width() - 2 * self.PAD_X) / COLS)

    def relayout(self):
        """Compute where each section header / emoji row sits; set the canvas height."""
        self.rows, y = [], self.PAD_TOP
        for si, (title, items) in enumerate(self.sections):
            self.rows.append((y, "header", title))
            y += self.HEADER_H
            for r in range((len(items) + COLS - 1) // COLS):
                self.rows.append((y, "row", (si, r * COLS)))
                y += self.CELL_H
        self.total_h = y + 8
        self.canvas.set_size_request(-1, max(self.total_h, 1))
        self.canvas.queue_draw()

    def cell_rect(self, si, i):
        for y, kind, payload in self.rows:
            if kind == "row" and payload[0] == si and payload[1] <= i < payload[1] + COLS:
                cw = self.cell_w()
                return self.PAD_X + (i - payload[1]) * cw, y, cw, self.CELL_H
        return None

    # -- drawing
    def on_draw(self, widget, cr):
        from gi.repository import PangoCairo
        if not self.sections:
            lay = PangoCairo.create_layout(cr)
            lay.set_font_description(self.empty_font)
            lay.set_text("No emoji found", -1)
            w, h = lay.get_pixel_size()
            cr.set_source_rgba(1, 1, 1, 0.4)
            cr.move_to((widget.get_allocated_width() - w) / 2, 60)
            PangoCairo.show_layout(cr, lay)
            return
        adj = self.scroll.get_vadjustment()
        top, bottom = adj.get_value() - self.CELL_H, adj.get_value() + adj.get_page_size() + self.CELL_H
        cw = self.cell_w()
        lay = PangoCairo.create_layout(cr)
        for y, kind, payload in self.rows:
            if y < top or y > bottom:
                continue
            if kind == "header":
                lay.set_font_description(self.header_font)
                lay.set_text(payload, -1)
                cr.set_source_rgba(1, 1, 1, 0.42)
                cr.move_to(self.PAD_X + 8, y + 10)
                PangoCairo.show_layout(cr, lay)
                continue
            si, start = payload
            items = self.sections[si][1]
            lay.set_font_description(self.emoji_font)
            for i in range(start, min(start + COLS, len(items))):
                x = self.PAD_X + (i - start) * cw
                if self.cursor == (si, i):
                    self.rounded(cr, x + 3, y + 2, cw - 6, self.CELL_H - 4, 10)
                    cr.set_source_rgba(1, 1, 1, 0.14)
                    cr.fill()
                lay.set_text(items[i].char, -1)
                w, h = lay.get_pixel_size()
                cr.set_source_rgba(1, 1, 1, 1)
                cr.move_to(x + (cw - w) / 2, y + (self.CELL_H - h) / 2)
                PangoCairo.show_layout(cr, lay)

    @staticmethod
    def rounded(cr, x, y, w, h, r):
        import math
        cr.new_sub_path()
        cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
        cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
        cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
        cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()

    # -- cursor / navigation
    def set_cursor(self, pos):
        self.cursor = pos
        self.canvas.queue_draw()
        if pos is None:
            self.app.set_footer_emoji(None)
            return
        si, i = pos
        self.app.set_footer_emoji(self.sections[si][1][i])
        rect = self.cell_rect(si, i)
        if rect:
            adj = self.scroll.get_vadjustment()
            y, h = rect[1], rect[3]
            if y < adj.get_value() + self.HEADER_H:
                adj.set_value(max(0, y - self.HEADER_H - 4))
            elif y + h > adj.get_value() + adj.get_page_size():
                adj.set_value(y + h - adj.get_page_size() + 8)

    def move(self, dx, dy):
        if not self.sections or self.cursor is None:
            return
        si, i = self.cursor
        n = len(self.sections[si][1])
        if dx:
            i += dx
            if i < 0 and si > 0:
                si -= 1
                i = len(self.sections[si][1]) - 1
            elif i >= n and si < len(self.sections) - 1:
                si, i = si + 1, 0
            i = max(0, min(len(self.sections[si][1]) - 1, i))
        if dy:
            col = i % COLS
            j = i + dy * COLS
            if 0 <= j < n:
                i = j
            elif dy > 0 and (i // COLS) < (n - 1) // COLS:
                i = n - 1
            elif dy > 0 and si < len(self.sections) - 1:
                si += 1
                i = min(col, len(self.sections[si][1]) - 1)
            elif dy < 0 and si > 0:
                si -= 1
                m = len(self.sections[si][1])
                i = min(((m - 1) // COLS) * COLS + col, m - 1)
        self.set_cursor((si, i))

    def on_click(self, _w, ev):
        cw = self.cell_w()
        for y, kind, payload in self.rows:
            if kind == "row" and y <= ev.y < y + self.CELL_H:
                si, start = payload
                i = start + int((ev.x - self.PAD_X) // cw)
                if 0 <= i - start < COLS and i < len(self.sections[si][1]):
                    self.choose(self.sections[si][1][i], paste=True)
                return True
        return False

    def choose(self, e, paste):
        if not e:
            return
        emoji_data.add_recent(e.char)
        cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
        cb.set_text(e.char, -1)
        cb.store()
        self.app.hide()
        if paste:
            paste_into_focused(0.18)

    def on_key(self, ev):
        k, st = ev.keyval, ev.state
        shift = st & Gdk.ModifierType.SHIFT_MASK
        moves = {Gdk.KEY_Left: (-1, 0), Gdk.KEY_Right: (1, 0), Gdk.KEY_Up: (0, -1), Gdk.KEY_Down: (0, 1)}
        if k in moves:
            self.move(*moves[k])
        elif k in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            if self.cursor:
                si, i = self.cursor
                self.choose(self.sections[si][1][i], paste=not shift)
        else:
            return False
        return True


class QuickPick(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="io.github.shanki200801.quickpick",
                         flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.win = None
        self.mode = None
        self.shown_at = 0
        self._emoji_view = None
        self.release_timer = 0

    # -- lifecycle
    def do_command_line(self, cl):
        args = cl.get_arguments()[1:]
        cmd = args[0] if args else "clipboard"
        if cmd == "quit":
            self.quit()
            return 0
        if cmd == "daemon":
            self.hold()          # stay resident, but build nothing until first use
            return 0
        if not self.win:
            self.hold()
            self.build()
        if cmd in ("clipboard", "emoji"):
            self.toggle(cmd)
        return 0

    def build(self):
        css = Gtk.CssProvider()
        css.load_from_path(os.path.join(HERE, "style.css"))
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css,
                                                 Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        w = self.win = Gtk.Window(application=self, title="QuickPick")
        add_class(w, "quickpick")
        w.set_decorated(False)
        w.set_resizable(False)
        w.set_skip_taskbar_hint(True)
        w.set_skip_pager_hint(True)
        w.set_keep_above(True)
        w.set_type_hint(Gdk.WindowTypeHint.UTILITY)
        visual = w.get_screen().get_rgba_visual()
        if visual and w.get_screen().is_composited():
            w.set_visual(visual)
        w.set_app_paintable(True)
        w.set_default_size(PANEL_W + 2 * SHADOW, PANEL_H + 2 * SHADOW)
        w.connect("key-press-event", self.on_key)
        w.connect("focus-out-event", self.on_focus_out)
        w.connect("delete-event", lambda *_: (self.hide(), True)[1])

        panel = add_class(Gtk.Box(orientation=Gtk.Orientation.VERTICAL), "qp-panel")
        panel.set_size_request(PANEL_W, PANEL_H)

        bar = add_class(Gtk.Box(spacing=8), "qp-searchbar")
        # GTK3 hides placeholder text while the entry has focus (always, here), so draw our own.
        self.entry = add_class(Gtk.SearchEntry(), "qp-search")
        self.entry.connect("search-changed", self.on_search)
        self.placeholder = label("", "qp-placeholder")
        self.placeholder.set_margin_start(30)
        self.placeholder.set_halign(Gtk.Align.START)
        overlay = Gtk.Overlay()
        overlay.add(self.entry)
        overlay.add_overlay(self.placeholder)
        overlay.set_overlay_pass_through(self.placeholder, True)
        bar.pack_start(overlay, True, True, 0)
        self.filter_btn = add_class(Gtk.Button(), "qp-filter")
        self.filter_btn.set_can_focus(False)
        self.filter_btn.set_valign(Gtk.Align.CENTER)
        self.filter_btn.connect("clicked", lambda *_: self.cycle_filter(1))
        bar.pack_start(self.filter_btn, False, False, 0)
        panel.pack_start(bar, False, False, 0)
        panel.pack_start(add_class(Gtk.Box(), "qp-divider"), False, False, 0)

        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.NONE)
        self.clip_view = ClipboardView(self)
        self._emoji_view = None   # built on first emoji open
        self.stack.add_named(self.clip_view.widget, "clipboard")
        panel.pack_start(self.stack, True, True, 0)

        footer = add_class(Gtk.Box(spacing=8), "qp-footer")
        self.footer_icon = Gtk.Image()
        self.footer_emoji = label("", "qp-footer-emoji")
        self.footer_title = label("", "qp-footer-title", ellipsize=True)
        footer.pack_start(self.footer_icon, False, False, 0)
        footer.pack_start(self.footer_emoji, False, False, 0)
        footer.pack_start(self.footer_title, True, True, 0)
        self.hint_slot = Gtk.Box()
        footer.pack_end(self.hint_slot, False, False, 0)
        panel.pack_start(footer, False, False, 0)
        w.add(panel)
        panel.show_all()

    def on_search(self, *_):
        self.placeholder.set_visible(not self.entry.get_text())
        self.view().refresh()

    @property
    def emoji_view(self):
        if self._emoji_view is None:
            self._emoji_view = EmojiView(self)
            self.stack.add_named(self._emoji_view.widget, "emoji")
        return self._emoji_view

    def view(self):
        return self.clip_view if self.mode == "clipboard" else self.emoji_view

    def query(self):
        return self.entry.get_text().strip()

    # -- show / hide
    def toggle(self, mode):
        if self.release_timer:
            GLib.source_remove(self.release_timer)
            self.release_timer = 0
        if self.win.get_visible() and self.mode == mode:
            self.hide()
            return
        self.mode = mode
        if mode == "emoji":
            self.emoji_view      # make sure it exists before switching to it
        self.stack.set_visible_child_name(mode)
        self.view().filter = 0   # every open starts unfiltered
        self.entry.set_text("")
        self.placeholder.set_text("Type to filter entries…" if mode == "clipboard" else "Search emoji & symbols…")
        self.placeholder.show()
        for c in self.hint_slot.get_children():
            self.hint_slot.remove(c)
        self.hint_slot.pack_start(hint_bar(self.view().hints), False, False, 0)
        self.hint_slot.show_all()
        if mode == "clipboard":
            self.footer_icon.set_from_icon_name("edit-paste-symbolic", Gtk.IconSize.MENU)
            self.footer_icon.show()
            self.footer_emoji.hide()
            self.footer_title.set_text("Clipboard History")
            self.clip_view.image_cache.clear()
            self.clip_view.reload()
        else:
            self.footer_icon.hide()
            self.footer_emoji.show()
            self.emoji_view.refresh()
        self.update_filter_label()
        self.place()
        self.shown_at = time.time()
        self.win.show()
        self.win.present()
        self.entry.grab_focus()

    def place(self):
        d = Gdk.Display.get_default()
        _, x, y = d.get_default_seat().get_pointer().get_position()
        geo = d.get_monitor_at_point(x, y).get_geometry()
        ww, wh = PANEL_W + 2 * SHADOW, PANEL_H + 2 * SHADOW
        self.win.move(geo.x + (geo.width - ww) // 2, geo.y + max(0, int(geo.height * 0.16) - SHADOW))

    def hide(self):
        if self.win:
            self.win.hide()
            self.clip_view.image_cache.clear()
            if self.release_timer:
                GLib.source_remove(self.release_timer)
            self.release_timer = GLib.timeout_add_seconds(RELEASE_AFTER, self.release)

    def release(self):
        """Hidden for a while: drop the window, views and caches and return memory to the OS."""
        self.release_timer = 0
        if self.win and not self.win.get_visible():
            self.win.destroy()
            self.win = None
            self._emoji_view = None
            self.clip_view = None
            import ctypes
            import gc
            gc.collect()
            try:
                ctypes.CDLL("libc.so.6").malloc_trim(0)
            except OSError:
                pass
        return False

    def on_focus_out(self, *_):
        if time.time() - self.shown_at > 0.4:
            self.hide()
        return False

    # -- footer / filter
    def set_footer_emoji(self, e):
        if self.mode != "emoji" or not self.win:
            return
        self.footer_emoji.set_text(e.char if e else "")
        self.footer_title.set_text(e.name.capitalize() if e else "Emoji")

    def cycle_filter(self, step):
        self.view().cycle_filter(step)
        self.update_filter_label()

    def update_filter_label(self):
        self.filter_btn.set_label(self.view().filter_name() + "  ▾")

    # -- keys
    def on_key(self, _w, ev):
        k = ev.keyval
        if k == Gdk.KEY_Escape:
            self.hide()
            return True
        if k == Gdk.KEY_Tab:
            self.cycle_filter(1)
            return True
        if k == Gdk.KEY_ISO_Left_Tab:
            self.cycle_filter(-1)
            return True
        v = self.view()
        if getattr(v, "last_query", None) != self.query():
            v.refresh()            # Enter/arrows pressed before the search debounce fired
        return v.on_key(ev)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] in ("-h", "--help"):
        print(__doc__.strip())
        sys.exit(0)
    sys.exit(QuickPick().run(sys.argv))
