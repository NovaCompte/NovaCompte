"""The showcase page (site/index.html): self-contained, every local file present, nothing loaded from elsewhere.

GitHub Pages serves the site/ folder as is. The page promises "aucune mesure d'audience": it must
not load a script, a font or an image from another site, since such a request tells a third party
who visits. Links (<a href>) may point to GitHub; resources (src, <link href>) stay local.
"""

import re
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path

SITE = Path(__file__).resolve().parents[1] / "site"
PAGE = SITE / "index.html"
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
        self.metas: dict[str, str] = {}  # name or property -> content
        self.videos: list[dict] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "script":
            self.scripts += 1
        if tag == "a" and values.get("href"):
            self.links.append(values["href"])
        if tag == "link" and values.get("href"):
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


def _parse() -> _Page:
    """The parsed page."""
    page = _Page()
    page.feed(PAGE.read_text(encoding="utf-8"))
    return page


def test_page_loads_nothing_from_another_site():
    page = _parse()
    assert page.scripts == 0
    css = (SITE / "style.css").read_text(encoding="utf-8")
    css_urls = re.findall(r"url\(\"?([^\")]+)\"?\)", css)
    for url in page.resources + css_urls:
        assert not re.match(r"^(https?:)?//", url), f"loaded from another site: {url}"


def test_every_local_file_exists():
    page = _parse()
    css = (SITE / "style.css").read_text(encoding="utf-8")
    local = [url for url in page.resources + page.links + re.findall(r"url\(\"?([^\")]+)\"?\)", css)
             if not re.match(r"^(https?:|mailto:|#)", url)]
    assert local, "the page cites no local file"
    for url in local:
        assert (SITE / url).is_file(), f"missing: site/{url}"


def test_anchors_lead_somewhere():
    text = PAGE.read_text(encoding="utf-8")
    ids = set(re.findall(r'id="([^"]+)"', text))
    for href in _parse().links:
        if href.startswith("#") and href != "#":
            assert href[1:] in ids, f"no section {href}"


def test_images_have_a_french_description_size_and_weight():
    images = _parse().images
    assert len(images) >= 7
    for image in images:
        src = image["src"]
        if src.endswith(".svg"):
            continue  # the logo next to the name, decorative (alt="")
        assert len(image.get("alt") or "") > 20, f"{src}: alternative text too short"
        assert image.get("width") and image.get("height"), f"{src}: width and height avoid a jump while loading"
        assert (SITE / src).stat().st_size <= MAX_IMAGE_BYTES, f"{src} is heavier than 400 KB"


def test_video_waits_for_a_click_and_has_captions():
    """The video is heavy: nothing of it loads before the visitor presses play, and it has captions."""
    page = _parse()
    assert len(page.videos) == 1
    video = page.videos[0]
    assert "controls" in video and video.get("preload") == "none" and "autoplay" not in video
    assert any(url.endswith(".vtt") for url in page.resources), "the video needs a captions track"


def test_captions_are_complete():
    """The captions run to the end of the text: a truncated file still loads, but shows nothing."""
    tracks = [url for url in _parse().resources if url.endswith(".vtt")]
    for url in tracks:
        text = (SITE / url).read_text(encoding="utf-8")
        assert text.startswith("WEBVTT")
        assert text.count("-->") >= 10, f"captions cut short: site/{url}"
        assert "\0" not in text
        assert text.rstrip().endswith("."), f"last caption cut: site/{url}"


def test_search_engines_find_one_address():
    """The page, its shared card and the sitemap all give the published address, and nothing hides the page."""
    page = _parse()
    assert page.canonical == [ADDRESS]
    assert page.metas["og:url"] == ADDRESS
    assert "noindex" not in page.metas.get("robots", "")
    urls = ET.parse(SITE / "sitemap.xml").getroot().findall("{*}url/{*}loc")
    assert [url.text for url in urls] == [ADDRESS]


def test_google_ownership_file_stays():
    """Google reads this file again from time to time: without it, access to Search Console is lost."""
    name = "google79275e27f74eb671.html"
    assert (SITE / name).read_text(encoding="utf-8").strip() == f"google-site-verification: {name}"


def test_shared_card_shows_an_existing_image():
    metas = _parse().metas
    assert metas["og:title"] and metas["og:description"]
    image = metas["og:image"]
    assert image.startswith(ADDRESS), "the card needs a full address"
    assert (SITE / image.removeprefix(ADDRESS)).is_file(), f"missing: {image}"


def test_font_ships_with_its_licence():
    assert (SITE / "assets" / "fonts" / "InterVariable.woff2").is_file()
    assert "SIL Open Font License" in (SITE / "assets" / "fonts" / "LICENSE.txt").read_text(encoding="utf-8")
