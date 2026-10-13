"""Phase 2B photography pass: self-hosted, documented, responsive photos on the public pages only.

Checks the markup contract (sizes reserved, hero loaded first, the rest lazy), that every file is
local, small and documented with its source and licence, and that the Apple example and the
workspace stay photo-free. No network (``block_network``)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from test_web_app import Env, block_network

ROOT = Path(__file__).resolve().parents[1]
IMG_DIR = ROOT / "src" / "gambit" / "web" / "static" / "img"
TEMPLATES = ROOT / "src" / "gambit" / "web" / "templates"
SOURCES_DOC = ROOT / "docs" / "brain" / "phase2b-photography-sources.md"


@pytest.fixture
def env(tmp_path, monkeypatch):
    block_network(monkeypatch)
    return Env(tmp_path)


def imgs(html):
    return re.findall(r"<img\b[^>]*>", html)


def attr(tag, name):
    match = re.search(rf'\b{name}="([^"]*)"', tag)
    return match.group(1) if match else None


def test_the_home_hero_photo_loads_first_with_its_size_reserved(env):
    _, html = env.page("/")
    hero = html.split('class="hero', 1)[1].split("</section>", 1)[0]
    tags = imgs(hero)
    assert len(tags) == 1
    tag = tags[0]
    assert "/static/img/owner-counter-" in attr(tag, "src") and attr(tag, "srcset") and attr(tag, "sizes")
    assert attr(tag, "width") and attr(tag, "height") and attr(tag, "alt")
    assert attr(tag, "fetchpriority") == "high" and attr(tag, "loading") != "lazy"


def test_the_home_page_has_no_more_than_four_photos_and_the_rest_load_lazily(env):
    _, html = env.page("/")
    tags = imgs(html)
    assert 2 <= len(tags) <= 4
    for tag in tags[1:]:
        assert attr(tag, "loading") == "lazy" and attr(tag, "width") and attr(tag, "height"), tag
        assert attr(tag, "alt") is not None


@pytest.mark.parametrize("path", ["/", "/for/owners", "/for/analysts"])
def test_every_photo_is_self_hosted_and_every_variant_exists(env, path):
    _, html = env.page(path)
    for tag in imgs(html):
        urls = [attr(tag, "src")] + [part.split()[0] for part in (attr(tag, "srcset") or "").split(",") if part.strip()]
        for url in urls:
            assert url.startswith("/static/img/"), url
            response = env.client.get(url)
            assert response.status_code == 200 and response.mimetype == "image/webp", url
            response.close()


def test_photo_files_are_small_webp_files():
    files = sorted(IMG_DIR.glob("*.webp"))
    assert files
    for file in files:
        assert file.read_bytes()[8:12] == b"WEBP" and file.stat().st_size < 120_000, file.name


def test_no_template_hotlinks_a_remote_image():
    for template in TEMPLATES.glob("*.html"):
        text = template.read_text(encoding="utf-8")
        assert not re.search(r'<img[^>]+src="https?://', text), template.name
        assert "images.pexels.com" not in text and "images.unsplash.com" not in text, template.name


def test_every_photo_file_is_documented_with_its_source_and_licence():
    doc = SOURCES_DOC.read_text(encoding="utf-8")
    assert "https://www.pexels.com/license/" in doc
    for file in IMG_DIR.glob("*.webp"):
        stem = re.sub(r"-\d+$", "", file.stem)
        assert stem in doc, stem


@pytest.mark.parametrize("path", ["/", "/for/owners"])
def test_the_photo_pages_credit_the_photographers(env, path):
    _, html = env.page(path)
    footer = html.split('class="pub-footer"', 1)[1]
    for name in ("Nguyễn Tiến Thịnh", "Kampus Production", "Andrea Piacquadio", "Pexels"):
        assert name in footer, name


@pytest.mark.parametrize("path", ["/demo/apple", "/demo/apple?step=2&guess=show", "/demo/apple/summary",
                                  "/demo/apple/dashboard", "/workspace", "/explore", "/start"])
def test_the_apple_example_questionnaire_and_workspace_stay_photo_free(env, path):
    _, html = env.page(path)
    assert imgs(html) == [], path
