"""The showcase page, in French (site/index.html) and in English (site/en/index.html): self-contained, every local file present, nothing loaded from elsewhere.

GitHub Pages serves the site/ folder as is. The page promises "aucune mesure d'audience": it must
not load a script, a font or an image from another site, since such a request tells a third party
who visits. Links (<a href>) may point to GitHub; resources (src, <link href>) stay local.
"""

import re
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path

import pytest

SITE = Path(__file__).resolve().parents[1] / "site"
PAGES = [SITE / "index.html", SITE / "en" / "index.html"]
ADDRESS = "https://novacompte.github.io/NovaCompte/"
MAX_IMAGE_BYTES = 400 * 1024


class _Page(HTMLParser):
    """Collects the tags of the page that load something, the links and the images."""

    def __init__(self) -> None:
        super().__init__()
        self.resources: list[str] = []  # URLs the browser loads by itself
        self.links: list[str] = []      # URLs of <a>, followed only on a click
        self.images: list[dict] = []
        self.scripts = 0
        self.canonical: list[str] = []  # read by search engines, never loaded
        self.languages: dict[str, str] = {}  # hreflang -> address, never loaded either
        self.metas: dict[str, str] = {}  # name or property -> content
        self.videos: list[dict] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "script":
            self.scripts += 1
        if tag == "a" and values.get("href"):
            self.links.append(values["href"])
        if tag == "link" and values.get("href"):
            if values.get("rel") == "alternate":
                self.languages[values["hreflang"]] = values["href"]
            else:
                (self.canonical if values.get("rel") == "canonical" else self.resources).append(values["href"])
        if tag == "meta" and (values.get("name") or values.get("property")):
            self.metas[values.get("name") or values["property"]] = values.get("content") or ""
        if values.get("src"):
            self.resources.append(values["src"])
        if values.get("poster"):
            self.resources.append(values["poster"])  # the still image of the video
        if tag == "video":
            self.videos.append(values)
        if tag == "img":
            self.images.append(values)


def _parse(path: Path) -> _Page:
    """The parsed page."""
    page = _Page()
    page.feed(path.read_text(encoding="utf-8"))
    return page


def _address(path: Path) -> str:
    """Published address of a page."""
    return ADDRESS + path.relative_to(SITE).as_posix().removesuffix("index.html")


both_pages = pytest.mark.parametrize("path", PAGES, ids=["fr", "en"])


@both_pages
def test_page_loads_nothing_from_another_site(path):
    page = _parse(path)
    assert page.scripts == 0
    css = (SITE / "style.css").read_text(encoding="utf-8")
    css_urls = re.findall(r"url\(\"?([^\")]+)\"?\)", css)
    for url in page.resources + css_urls:
        assert not re.match(r"^(https?:)?//", url), f"loaded from another site: {url}"


@both_pages
def test_every_local_file_exists(path):
    page = _parse(path)
    css = (SITE / "style.css").read_text(encoding="utf-8")
    cited = [(path.parent, url) for url in page.resources + page.links]
    cited += [(SITE, url) for url in re.findall(r"url\(\"?([^\")]+)\"?\)", css)]
    local = [(folder, url) for folder, url in cited if not re.match(r"^(https?:|mailto:|#)", url)]
    assert local, "the page cites no local file"
    for folder, url in local:
        target = folder / url
        assert (target / "index.html" if url.endswith("/") else target).is_file(), f"missing: {url}"


@both_pages
def test_anchors_lead_somewhere(path):
    text = path.read_text(encoding="utf-8")
    ids = set(re.findall(r'id="([^"]+)"', text))
    for href in _parse(path).links:
        if href.startswith("#") and href != "#":
            assert href[1:] in ids, f"no section {href}"


@both_pages
def test_images_have_a_description_size_and_weight(path):
    images = _parse(path).images
    assert len(images) >= 7
    for image in images:
        src = image["src"]
        if src.endswith(".svg"):
            continue  # the logo next to the name, decorative (alt="")
        assert len(image.get("alt") or "") > 20, f"{src}: alternative text too short"
        assert image.get("width") and image.get("height"), f"{src}: width and height avoid a jump while loading"
        assert (path.parent / src).stat().st_size <= MAX_IMAGE_BYTES, f"{src} is heavier than 400 KB"


@both_pages
def test_video_waits_for_a_click_and_has_captions(path):
    """The video is heavy: nothing of it loads before the visitor presses play, and it has captions."""
    page = _parse(path)
    assert len(page.videos) == 1
    video = page.videos[0]
    assert "controls" in video and video.get("preload") == "none" and "autoplay" not in video
    assert any(url.endswith(".vtt") for url in page.resources), "the video needs a captions track"


@both_pages
def test_captions_are_complete(path):
    """The captions run to the end of the text: a truncated file still loads, but shows nothing."""
    tracks = [url for url in _parse(path).resources if url.endswith(".vtt")]
    for url in tracks:
        text = (path.parent / url).read_text(encoding="utf-8")
        assert text.startswith("WEBVTT")
        assert text.count("-->") >= 10, f"captions cut short: site/{url}"
        assert "\0" not in text
        assert text.rstrip().endswith("."), f"last caption cut: site/{url}"


@both_pages
def test_search_engines_find_one_address(path):
    """The page, its shared card and the sitemap all give the published address, and nothing hides the page."""
    page = _parse(path)
    assert page.canonical == [_address(path)]
    assert page.metas["og:url"] == _address(path)
    assert "noindex" not in page.metas.get("robots", "")
    urls = ET.parse(SITE / "sitemap.xml").getroot().findall("{*}url/{*}loc")
    assert [url.text for url in urls] == [_address(page) for page in PAGES]


@both_pages
def test_each_page_names_the_other_language(path):
    """Search engines and visitors go from one language to the other; French is the page by default."""
    page = _parse(path)
    assert page.languages == {"fr": ADDRESS, "en": ADDRESS + "en/", "x-default": ADDRESS}
    assert ("en/" if path == PAGES[0] else "../") in page.links


def test_both_pages_have_the_same_blocks():
    """A block added or removed in French is so in English: same tags, same pictures."""
    french, english = (re.findall(r"<(\w+)", re.sub(r"<!--.*?-->", "", path.read_text(encoding="utf-8"), flags=re.S)) for path in PAGES)
    assert english == french
    names = [[image["src"].rsplit("/", 1)[-1] for image in _parse(path).images] for path in PAGES]
    assert names[0] == names[1]


def test_google_ownership_file_stays():
    """Google reads this file again from time to time: without it, access to Search Console is lost."""
    name = "google79275e27f74eb671.html"
    assert (SITE / name).read_text(encoding="utf-8").strip() == f"google-site-verification: {name}"


@both_pages
def test_shared_card_shows_an_existing_image(path):
    metas = _parse(path).metas
    assert metas["og:title"] and metas["og:description"]
    image = metas["og:image"]
    assert image.startswith(ADDRESS), "the card needs a full address"
    assert (SITE / image.removeprefix(ADDRESS)).is_file(), f"missing: {image}"


def test_font_ships_with_its_licence():
    assert (SITE / "assets" / "fonts" / "InterVariable.woff2").is_file()
    assert "SIL Open Font License" in (SITE / "assets" / "fonts" / "LICENSE.txt").read_text(encoding="utf-8")
