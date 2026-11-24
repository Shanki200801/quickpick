"""Clipboard history backend: CopyQ does the capturing and storage, we just read/act.

Every action re-finds its item by a content key right before acting, because row
numbers shift whenever something new is copied while the window is open.
"""
import json
import re
import subprocess

MAX_ITEMS = 200
TIME_MIME = "application/x-quickpick-time"
APP_MIME = "application/x-quickpick-app"
STAMP_NAME = "QuickPick: remember time and source"

# JS helpers shared by every script: key(i) identifies an item by its content.
_JS_COMMON = r"""
function imgFormat(i) {
  var fm = str(read('?', i)).split(String.fromCharCode(10));
  for (var k = 0; k < fm.length; k++) if (fm[k].indexOf('image/') === 0) return fm[k];
  return '';
}
function key(i) {
  var img = imgFormat(i);
  if (img) return 'img:' + img + ':' + read(img, i).length;
  var t = str(read('text/plain', i));
  return 'txt:' + t.length + ':' + t.substr(0, 200) + ':' + t.substr(-200);
}
function find(k) {
  for (var i = 0; i < size(); i++) if (key(i) === k) return i;
  return -1;
}
"""

_JS_LOAD = _JS_COMMON + r"""
var P = plugins.itempinned, n = Math.min(size(), %d), out = [];
for (var i = 0; i < n; i++) {
  var img = imgFormat(i), t = str(read('text/plain', i));
  out.push({
    key: key(i), text: t.substr(0, 20000), len: t.length, img: img,
    imgLen: img ? read(img, i).length : 0,
    pinned: P.isPinned(i),
    time: str(read('%s', i)), app: str(read('%s', i))
  });
}
print(JSON.stringify(out));
""" % (MAX_ITEMS, TIME_MIME, APP_MIME)


def _eval(script, timeout=5):
    try:
        r = subprocess.run(["copyq", "eval", "-"], input=script, capture_output=True,
                           text=True, timeout=timeout)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode == 0 else None


def _js_str(s):
    return json.dumps(s)


def available():
    return _eval("print('ok')") == "ok"


def ensure_stamp_command():
    """Add a CopyQ automatic command that tags new items with time + source window."""
    script = r"""
var cmds = commands();
for (var i = 0; i < cmds.length; i++) if (cmds[i].name === %s) { print('exists'); abort(); }
cmds.push({
  name: %s, automatic: true,
  cmd: 'copyq:\nsetData("%s", String(Date.now()))\n'
     + 'setData("%s", str(data("application/x-copyq-owner-window-title")))'
});
setCommands(cmds);
print('added');
""" % (_js_str(STAMP_NAME), _js_str(STAMP_NAME), TIME_MIME, APP_MIME)
    return _eval(script)


URL_RE = re.compile(r"^\s*(https?://|www\.)\S+\s*$", re.I)
COLOR_RE = re.compile(r"^\s*(#[0-9a-f]{3,8}|rgba?\([^)]*\))\s*$", re.I)


def kind_of(item):
    if item["img"]:
        return "image"
    t = item["text"]
    if URL_RE.match(t):
        return "link"
    if COLOR_RE.match(t):
        return "color"
    return "text"


def load():
    out = _eval(_JS_LOAD)
    if not out:
        return []
    try:
        items = json.loads(out)
    except json.JSONDecodeError:
        return []
    for it in items:
        it["kind"] = kind_of(it)
        try:
            it["time"] = int(it["time"]) / 1000 if it["time"] else None
        except ValueError:
            it["time"] = None
    return items


def _act(key, body):
    return _eval(_JS_COMMON + "var i = find(%s); if (i < 0) { print('missing'); abort(); }\n%s"
                 % (_js_str(key), body))


def activate(key):
    """Put the item on the clipboard (CopyQ also moves it to the top)."""
    return _act(key, "select(i); change(0, '%s', String(Date.now())); print('ok');" % TIME_MIME) == "ok"


def remove(key):
    return _act(key, "remove(i); print('ok');") == "ok"


def toggle_pin(key):
    return _act(key, "var P = plugins.itempinned; if (P.isPinned(i)) P.unpin(i);"
                     " else P.pin(i); print('ok');") == "ok"


def image_bytes(key, fmt):
    """Raw image data for the preview."""
    idx = _act(key, "print(String(i));")
    if not idx or not idx.isdigit():
        return None
    try:
        r = subprocess.run(["copyq", "read", fmt, idx], capture_output=True, timeout=5)
    except subprocess.TimeoutExpired:
        return None
    return r.stdout if r.returncode == 0 else None
