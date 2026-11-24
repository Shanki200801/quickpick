"""Emoji data from IBus's dictionaries (keywords included), plus recents."""
import json
import os

import gi
gi.require_version("IBus", "1.0")
from gi.repository import IBus

SKIN = set("\U0001F3FB\U0001F3FC\U0001F3FD\U0001F3FE\U0001F3FF")
# Shared with the Ulauncher emoji extension, so both show the same recents.
RECENT = os.path.join(os.environ.get("XDG_CACHE_HOME", os.path.expanduser("~/.cache")),
                      "ulauncher-emoji-recent.json")
# Most-used emojis (roughly, from public usage stats) get a small ranking boost.
POPULAR = set("😂❤️🤣👍😭🙏😘🥰😍😊🎉😁💕🥺😅🔥☺️🤦🤷🙄😆🤗😉🎂🤔👏🙂😳🥳😎👌💜😔💪✨💖👀😋😏😢👉💗😩💯🌹💞🎈💙😃😡💐😜🙈🤞😄🤤🙌🤪❣️😀💋💀👇💔😌💓🤩🙃😬😱😴🤭😐🌞😒😇🌸😈🎶✌️🎊🥵😞💚☀️🖤💰😚👑🎁💥🙋☹️😑🥴👈💩✅👋🤮😤🤢🌟❗😥🌈💛😝😫😲‼️🔴🌻🤯💃👊🤬😕⚡☕🍀💦⭐🦋🤨🌺🤘🌷💝💤🤝😓💘🍻😟😣🧐😠🤠😻🌙😛🤙🙊🫶🥹🫡")
# Everyday words people type that IBus's keyword lists don't use.
ALIASES = {"happy": ["smile", "smiling", "grinning"], "lol": ["laugh", "joy"], "haha": ["laugh", "joy"],
           "lmao": ["laugh", "rolling"], "omg": ["shocked", "scream", "astonished"], "sad": ["sad", "cry"],
           "yes": ["check", "ok", "thumbs"], "no": ["cross", "prohibited", "no"], "thanks": ["pray", "folded"],
           "cool": ["sunglasses", "cool"], "angry": ["angry", "pouting", "rage"], "kiss": ["kiss"],
           "dead": ["skull"], "think": ["thinking"], "money": ["money", "dollar"], "bday": ["birthday", "cake"]}
CATEGORY_ORDER = ["Smileys & Emotion", "People & Body", "Animals & Nature", "Food & Drink",
                  "Travel & Places", "Activities", "Objects", "Symbols", "Flags"]


class Emoji:
    __slots__ = ("char", "name", "words", "category")

    def __init__(self, char, name, words, category):
        self.char, self.name, self.words, self.category = char, name, words, category


def _dict_paths():
    lang = (os.environ.get("LANG") or "en").split(".")[0]
    seen, paths = set(), []
    for name in ("en", lang.split("_")[0], lang):
        path = f"/usr/share/ibus/dicts/emoji-{name}.dict"
        if name not in seen and os.path.exists(path):
            seen.add(name)
            paths.append(path)
    return paths


def load():
    merged = {}
    for path in _dict_paths():
        for e in IBus.EmojiData.load(path):
            ch = e.get_emoji()
            words = {w.lower() for w in e.get_annotations()} | set(e.get_description().lower().split())
            if ch in merged:
                merged[ch].words |= words
            else:
                merged[ch] = Emoji(ch, e.get_description(), words, e.get_category() or "Other")
    best = {}
    for ch in merged:  # keep ❤️ over plain-text ❤
        k = ch.replace("️", "")
        if k not in best or ch.count("️") > best[k].count("️"):
            best[k] = ch
    keep = set(best.values())
    return [e for ch, e in merged.items() if ch in keep and not any(c in SKIN for c in ch)]


def search(emojis, query, limit=90):
    words = query.lower().split()
    if not words:
        return []
    ranked = []
    for e in emojis:
        total, name = 0, e.name.lower()
        name_words = name.split()
        for q in words:
            best = 0
            for cand in [q] + ALIASES.get(q, []):
                if cand in name_words:
                    s = 14           # word is in the emoji's own name: strongest signal
                elif cand in e.words:
                    s = 10
                elif any(w.startswith(cand) for w in e.words):
                    s = 6
                elif cand in name:
                    s = 3
                else:
                    s = 0
                best = max(best, s - (1 if cand != q else 0))
            if not best:
                total = 0
                break
            total += best
        if total:
            if name == " ".join(words):
                total += 20
            if e.char in POPULAR or e.char.replace("\ufe0f", "") in POPULAR:
                total += 5
            ranked.append((total - len(name) / 100, e))
    ranked.sort(key=lambda r: -r[0])
    return [e for _, e in ranked[:limit]]


def recents():
    try:
        return json.load(open(RECENT))
    except Exception:
        return []


def add_recent(ch):
    r = [c for c in recents() if c != ch]
    r.insert(0, ch)
    os.makedirs(os.path.dirname(RECENT), exist_ok=True)
    json.dump(r[:30], open(RECENT, "w"))
