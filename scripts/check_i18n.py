"""What is left to translate in the interface: texts of index.html and French sentences of frontend/js.

    python scripts/check_i18n.py                     # count per screen and per module
    python scripts/check_i18n.py --detail loans.js   # the sentences of one module or screen (tab-credits)

    python scripts/check_i18n.py --detail server     # the messages of backend/ without their English

The French sentence is the key of its translation (see frontend/js/i18n.js). Three things are
checked: every text of the page has its English in frontend/js/i18n/en.js, every t() or tn() call
of the modules too, and no French sentence is written outside t(). The last check is a guess: a
string with an accent or with a common French word next to a space. tests/test_frontend_i18n.py
requires zero for the screens and modules listed there as translated.
"""

import argparse
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.server_texts import server_texts  # noqa: E402

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
JS = FRONTEND / "js"
ENGLISH = JS / "i18n" / "en.js"
TEXT_ATTRIBUTES = ("title", "aria-label", "placeholder", "alt", "data-empty")
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
# The same in both languages, or never shown to an English user as a sentence of the interface.
SAME = {"NovaCompte", "Français", "English", "beta", "Claude", "MCP", "OK"}
ACCENT = re.compile(r"[àâçéèêëîïôûùüœÀÂÇÉÈÊËÎÏÔÛÙÜŒ«»]")
FRENCH_WORD = re.compile(
    r"(?i)(?<![\w-])(le|la|les|des|un|une|du|de|pour|sur|avec|aucun|aucune|votre|vos|dans|est|sont|pas|par|et|ou|ce|cette|en|au|aux)(?![\w-])"
)


def normalize(text: str) -> str:
    """One space for each run of white space, as i18n.js looks its sentences up."""
    return re.sub(r"\s+", " ", text).strip()


def load_english(path: Path = ENGLISH) -> dict[str, str]:
    """The dictionary French sentence -> English sentence; ValueError when a sentence is there twice."""
    source = path.read_text(encoding="utf-8")
    body = source[source.index("I18N_MESSAGES.en = ") + len("I18N_MESSAGES.en = "):].rstrip().rstrip(";")

    def unique(pairs):
        keys = [key for key, _ in pairs]
        twice = {key for key in keys if keys.count(key) > 1}
        if twice:
            raise ValueError(f"sentence translated twice in en.js: {sorted(twice)}")
        return dict(pairs)

    return json.loads(body, object_pairs_hook=unique)


class _PageTexts(HTMLParser):
    """Collect (screen, text) for every text a user reads or hears; screen is the id of the tab panel or "page"."""

    def __init__(self) -> None:
        super().__init__()
        self.stack: list[tuple[str, str | None]] = []
        self.texts: list[tuple[str, str]] = []

    def _screen(self) -> str:
        return next((screen for _, screen in reversed(self.stack) if screen), "page")

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        screen = attributes.get("id") if tag == "section" and "tab-panel" in (attributes.get("class") or "") else None
        if tag == "dialog":
            screen = attributes.get("id")
        if tag not in VOID:
            self.stack.append((tag, screen))
        for name in TEXT_ATTRIBUTES:
            if attributes.get(name):
                self.texts.append((screen or self._screen(), attributes[name]))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.stack.pop()

    def handle_endtag(self, tag):
        while self.stack and self.stack.pop()[0] != tag:
            pass

    def handle_data(self, data):
        if self.stack and self.stack[-1][0] not in ("script", "style"):
            self.texts.append((self._screen(), data))


def untranslated_page(page: str, english: dict[str, str]) -> dict[str, list[str]]:
    """Texts of the page without an English sentence, per screen, in the order of the page."""
    parser = _PageTexts()
    parser.feed(page)
    left: dict[str, list[str]] = {}
    for screen, raw in parser.texts:
        text = normalize(raw)
        if re.search(r"[^\W\d_]{2}", text) and text not in english and text not in SAME:
            if text not in left.setdefault(screen, []):
                left[screen].append(text)
    return {screen: texts for screen, texts in left.items() if texts}


def js_strings(source: str) -> list[tuple[int, str]]:
    """Every string of a JavaScript source with its position, comments and regular expressions left out.

    A template literal gives its text with each ${...} written {}; the strings inside the braces
    are given on their own.
    """
    found: list[tuple[int, str]] = []
    escapes = {"n": "\n", "t": "\t", "r": "\r"}

    def quoted(i: int, quote: str) -> int:
        start, out = i, []
        i += 1
        while i < len(source) and source[i] != quote:
            if source[i] == "\\":
                if source[i + 1] == "u" and re.match(r"[0-9a-fA-F]{4}", source[i + 2:i + 6]):
                    out.append(chr(int(source[i + 2:i + 6], 16)))
                    i += 6
                    continue
                out.append(escapes.get(source[i + 1], source[i + 1]))
                i += 2
                continue
            if quote == "`" and source.startswith("${", i):
                out.append("{}")
                i = code(i + 2, "}") + 1
                continue
            out.append(source[i])
            i += 1
        found.append((start, "".join(out)))
        return i + 1

    def code(i: int, stop: str | None) -> int:
        depth = 0
        last = ""  # last significant character: tells a division from a regular expression
        while i < len(source):
            char = source[i]
            if source.startswith("//", i):
                i = source.find("\n", i)
                if i < 0:
                    return len(source)
                continue
            if source.startswith("/*", i):
                i = source.index("*/", i) + 2
                continue
            if char in "\"'`":
                i = quoted(i, char)
                last = char
                continue
            if char == "/" and (last in "(,=:[!&|?{};\n" or re.search(r"\breturn\s*$", source[max(0, i - 12):i])):
                i += 1
                in_class = False
                while source[i] != "/" or in_class:
                    if source[i] == "\\":
                        i += 1
                    elif source[i] == "[":
                        in_class = True
                    elif source[i] == "]":
                        in_class = False
                    i += 1
                i += 1
                last = "/"
                continue
            if char == "{":
                depth += 1
            elif char == "}":
                if stop == "}" and depth == 0:
                    return i
                depth -= 1
            if not char.isspace():
                last = char
            i += 1
        return i

    code(0, None)
    return sorted(found)


_T_CALL = re.compile(r"(?<![\w.$])(?:window\.|window\.i18n\.|i18n\.)?t\(\s*$")
_TN_CALL = re.compile(r"(?<![\w.$])(?:window\.|window\.i18n\.|i18n\.)?tn\(")


def _argument_of_tn(source: str, position: int) -> bool:
    """Whether the string at position is the singular or the plural of a tn(count, one, other) call."""
    start = source.rfind("tn(", max(0, position - 600), position)
    if start < 0 or not _TN_CALL.search(source[max(0, start - 12):start + 3]):
        return False
    depth, commas, quote = 0, 0, ""
    i = start + 3
    while i < position:
        char = source[i]
        if quote:
            if char == "\\":
                i += 1
            elif char == quote:
                quote = ""
        elif char in "\"'`":
            quote = char
        elif char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
            if depth < 0:
                return False
        elif char == "," and depth == 0:
            commas += 1
        i += 1
    return not quote and depth == 0 and commas in (1, 2)


def looks_french(text: str) -> bool:
    """A sentence for the user: an accent, a French quote, or a French word beside other words."""
    if not re.search(r"[^\W\d_]{2}", text) or re.fullmatch(r"[\w./#:-]+", text) and not ACCENT.search(text):
        return False
    return bool(ACCENT.search(text) or (" " in text.strip() and FRENCH_WORD.search(text)))


def check_module(source: str, english: dict[str, str]) -> dict[str, list[str]]:
    """{"missing": t()/tn() sentences without their English, "outside": French sentences outside t()}."""
    missing, outside = [], []
    for position, text in js_strings(source):
        if _T_CALL.search(source[max(0, position - 40):position]) or _argument_of_tn(source, position):
            if text not in english and text not in SAME:
                missing.append(text)
        elif looks_french(text) and text not in SAME:
            outside.append(text)
    return {"missing": missing, "outside": outside}


def load_server_english(path: Path = JS / "i18n" / "en-server.js") -> dict[str, str]:
    """The English of the texts of the server (I18N_SERVER), then of its computed labels (I18N_SERVER_LABELS)."""
    source = path.read_text(encoding="utf-8")
    return {key: value for body in re.findall(r"^window\.\w+ = (\{.*?^\});", source, re.S | re.M) for key, value in json.loads(body).items()}


def untranslated_server(english: dict[str, str]) -> dict[str, str]:
    """{sentence: place} of the texts of backend/ without their English."""
    known = load_server_english().keys() | english.keys() | SAME
    return {text: place for text, place in server_texts(looks_french).items() if text not in known}


def modules() -> list[Path]:
    """The modules of the interface, the dictionaries and i18n.js itself left out."""
    return [path for path in sorted(JS.glob("*.js")) if path.name != "i18n.js"]


def unused_translations(english: dict[str, str]) -> list[str]:
    """Sentences of en.js that no page text and no string of a module uses any more."""
    parser = _PageTexts()
    parser.feed((FRONTEND / "index.html").read_text(encoding="utf-8"))
    used = {normalize(text) for _, text in parser.texts}
    for path in modules():
        used |= {text for _, text in js_strings(path.read_text(encoding="utf-8"))}
    return [sentence for sentence in english if sentence not in used]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--detail", metavar="NAME", action="append", default=[], help="module (loans.js), screen (tab-credits) or server")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    english = load_english()
    page = untranslated_page((FRONTEND / "index.html").read_text(encoding="utf-8"), english)
    left = {path.name: check_module(path.read_text(encoding="utf-8"), english) for path in modules()}
    server = untranslated_server(english)
    if args.detail:
        for name in args.detail:
            print(f"== {name}")
            if name == "server":
                for text, place in server.items():
                    print("  ", place, json.dumps(text, ensure_ascii=False))
            for text in page.get(name, []) + left.get(name, {}).get("missing", []) + left.get(name, {}).get("outside", []):
                print("  ", json.dumps(text, ensure_ascii=False))
        return 0
    for screen, texts in page.items():
        print(f"{len(texts):5}  {screen}")
    for name, found in left.items():
        if found["missing"] or found["outside"]:
            print(f"{len(found['missing']) + len(found['outside']):5}  {name}")
    if server:
        print(f"{len(server):5}  server")
    total = sum(map(len, page.values())) + sum(len(f["missing"]) + len(f["outside"]) for f in left.values()) + len(server)
    print(f"{total:5}  to translate, {len(english)} translated, {len(unused_translations(english))} unused")
    return 0


if __name__ == "__main__":
    sys.exit(main())
