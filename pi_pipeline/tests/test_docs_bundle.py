"""tools/build_docs_bundle.py: routes, link rewriting and navigation order (pure functions; no git, no network)."""
import importlib.util
import os

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
spec = importlib.util.spec_from_file_location("build_docs_bundle", os.path.join(ROOT, "tools", "build_docs_bundle.py"))
B = importlib.util.module_from_spec(spec)
spec.loader.exec_module(B)


@pytest.mark.parametrize("path,route", [
    ("docs/README.md", ""),
    ("docs/STATUS.md", "STATUS"),
    ("docs/guides/cheatsheet.md", "guides/cheatsheet"),
    ("docs/guides/README.md", "guides"),
    ("docs/planned/ai-head/README.md", "planned/ai-head"),
    ("blueprints/README.md", "blueprints"),
    ("docs/hardware/build-logs/i2s-audio-build-log.md", "hardware/build-logs/i2s-audio-build-log"),
    ("pi_pipeline/voice/README.md", "code/pi_pipeline/voice"),
    ("pi_pipeline/README.md", "code/pi_pipeline"),
    ("tools/README.md", "code/tools"),
    ("README.md", "about"),
    ("pi_pipeline/tests/README.md", None),
    ("rl_training/opencat-gym/trained/notes.md", None),
])
def test_route_for(path, route):
    assert B.route_for(path) == route


PAGES = {"docs/guides/cheatsheet.md": "guides/cheatsheet", "docs/README.md": "", "docs/guides/README.md": "guides",
         "pi_pipeline/voice/README.md": "code/pi_pipeline/voice"}
ASSETS = {"docs/guides/operating-g2-quick-guide.pdf"}


def rw(text, src="docs/rl/README.md"):
    warnings = []
    out = B.rewrite_links(text, src, PAGES, ASSETS, "/docs", "/docs/_assets", "https://example.org/r", warnings)
    return out, warnings


def test_page_links_become_routes_and_keep_anchors():
    out, w = rw("[a](../guides/cheatsheet.md#setup) and [b](../README.md) and [c](../guides/)")
    assert "(/docs/guides/cheatsheet#setup)" in out and "(/docs)" in out and "(/docs/guides)" in out and not w


def test_asset_code_and_external_links():
    out, w = rw("[pdf](../guides/operating-g2-quick-guide.pdf) [code](../../pi_pipeline/voice/README.md) "
                "[src](../../tools/g2_aliases.sh) [web](https://example.com/x) [here](#top)")
    assert "(/docs/_assets/docs/guides/operating-g2-quick-guide.pdf)" in out
    assert "(/docs/code/pi_pipeline/voice)" in out
    assert "(https://example.org/r/blob/{branch}/tools/g2_aliases.sh)" in out
    assert "(https://example.com/x)" in out and "(#top)" in out and not w


def test_links_inside_code_fences_are_left_alone_and_missing_targets_warn():
    out, w = rw("```\n[a](../guides/cheatsheet.md)\n```\n[gone](../nope.md)")
    assert "(../guides/cheatsheet.md)" in out
    assert w and "nope.md" in w[0]


def test_slug_matches_github_style():
    assert B.slug("1. Setup and `g2`") == "1-setup-and-g2"
    assert B.slug("Stop and safety") == "stop-and-safety"


def test_title_summary_and_headings():
    md = "# The title\n\nFirst paragraph with a [link](x.md) and `code`.\n\n## Part one\n### Sub\n```\n## not a heading\n```\n"
    assert B.title_of(md, "x") == "The title"
    assert B.summary_of(md) == "First paragraph with a link and code."
    assert [h["text"] for h in B.headings_of(md)] == ["Part one", "Sub"]


@pytest.mark.parametrize("path,excluded", [
    ("docs/plan-detail/phase7-voice.md", True), ("docs/planned/ai-head/README.md", True), ("docs/archive/history.md", True),
    ("docs/research/community-projects.md", True), ("docs/rl/real-walk-log.md", True),
    ("docs/backlog.md", True), ("docs/maintaining-docs.md", True),
    ("docs/STATUS.md", True), ("docs/project-plan.md", True), ("docs/guides/cheatsheet.md", False), ("docs/rl/training-pipeline.md", False), ("blueprints/README.md", False),
])
def test_working_notes_are_excluded(path, excluded):
    assert B.is_excluded(path) is excluded


def test_excluded_files_are_not_assets():
    assert not B.is_asset("docs/planned/ai-head/plan.html")
    assert B.is_asset("docs/guides/operating-g2-quick-guide.pdf")


def test_front_matter_is_split_from_the_page():
    meta, body = B.parse_front("---\naudience: builder\nkind: guide\n---\n# Title\n\nText.\n")
    assert meta == {"audience": "builder", "kind": "guide"} and body.startswith("# Title")
    assert B.parse_front("# Title\n") == ({}, "# Title\n")


def test_link_to_a_working_note_is_reported(monkeypatch):
    out, w = rw("[log](real-walk-log.md)")
    assert w and w[0].startswith(B.LEFT_OUT)


def test_top_level_layout_groups_every_name_once():
    names = [n for _, group in B.TOP_LAYOUT for n in group]
    assert len(names) == len(set(names))
    assert set(B.SECTION_DEFAULTS) <= set(B.SECTIONS)


def test_log_style_pages_are_not_published():
    for path in ("docs/vision/capture-progress.md", "docs/vision/wall-check-plan.md", "docs/hardware/build-logs/i2s-audio-build-log.md", "docs/hardware/build-logs/pi-biboard-build-notes.md"):
        assert B.is_excluded(path), path


def test_navigation_titles_must_fit_the_sidebar():
    nodes = [{"route": "a", "title": "Guides", "children": [{"route": "a/b", "title": "Settings and switches"}]},
             {"route": "c", "title": "How it works in detail", "children": [{"route": "c/d", "title": "A title that is far too long for the sidebar"}]}]
    bad = {r for r, _t, _w in B.nav_title_problems(nodes)}
    assert bad == {"c", "c/d"}


def test_every_title_in_the_nav_titles_file_fits_and_every_route_in_the_order_file_is_listed_once():
    titles = B.load_nav_titles()
    top = {r for _l, rs in B.load_nav_order()["top"] for r in rs}
    for route, title in titles.items():
        words, chars = len(title.split()), len(title)
        limit = (B.NAV_TOP_WORDS, B.NAV_TOP_CHARS) if route in top or route == "" else (B.NAV_CHILD_WORDS, B.NAV_CHILD_CHARS)
        assert words <= limit[0] and chars <= limit[1], (route, title)
    seen = []
    for parent, groups in B.load_nav_order().items():
        for _label, routes in groups:
            seen += routes
    assert len(seen) == len(set(seen)), "a route is listed twice in docs/nav-order.json"


def test_an_asset_url_can_be_absolute_and_an_image_link_follows_it():
    out = B.rewrite_links("![x](../images/a.png)", "docs/rl/README.md", PAGES, {"docs/images/a.png"}, "/docs", "https://h/BittleX/assets", "https://example.org/r", [])
    assert "(https://h/BittleX/assets/docs/images/a.png)" in out
