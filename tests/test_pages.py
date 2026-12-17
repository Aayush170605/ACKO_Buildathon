"""The pages carry a few facts of their own: the home page shows them before anyone logs in.
These tests fail when such a copy stops matching the rules engine."""

import json
import re
from pathlib import Path

import pytest

from backend import rules

ROOT = Path(__file__).parent.parent
CUSTOMER = (ROOT / "customer-app" / "app.js").read_text(encoding="utf-8")
SHARED = (ROOT / "shared" / "ui.js").read_text(encoding="utf-8")
DATABASE = ROOT / "backend" / "static" / "database.html"


def test_the_home_page_shows_the_engine_s_wear_rates():
    found = re.search(r"const WEAR = \{(.*?)\};", CUSTOMER)
    page = {part: int(percent) for part, percent in re.findall(r"(\w+): (\d+)", found[1])}
    engine = {part: round(rate * 100) for part, rate in rules.DEPRECIATION.items()}
    assert {**page, "rubber": page["plastic"]} == engine  # one bar: "Plastic and rubber"


def test_the_home_page_shows_the_engine_s_metal_rates():
    page = json.loads(re.search(r"const METAL = (\[.*?\]);\n", CUSTOMER)[1])
    assert page == [[m, round(r * 100)] for m, r in rules.METAL_DEPRECIATION] + [[None, round(rules.METAL_DEPRECIATION_OVER_60 * 100)]]


def test_the_example_payout_is_what_the_engine_works_out():
    part = {"bumper": "plastic", "bonnet": "metal", "wing": "paint", "labour": "labour"}
    lines = re.findall(r'\{ id: "(\w+)", name: "([^"]+)", asks: (\d+), pays: (\d+)', CUSTOMER)
    estimate = [{"item": name, "part_type": part[i], "amount_inr": int(asks)} for i, name, asks, _ in lines]
    r = rules.calculate_payout(estimate, 700_000, "2024-05-10", "2026-12-10")  # 2 years and 7 months old
    assert [x.payable_inr for x in r.lines] == [int(pays) for *_, pays in lines]
    home = (ROOT / "customer-app" / "index.html").read_text(encoding="utf-8")
    assert f'<span>We pay</span><span class="num">{rules.inr(r.payable_inr)}</span>' in home


def test_both_pages_ask_for_the_documents_the_engine_asks_for():
    block = re.search(r"const DOCS_BY_TYPE = \{(.*?)\n\};", SHARED, re.S)[1]
    page = {kind: re.findall(r'"(\w+)"', docs) for kind, docs in re.findall(r"(\w+): \[(.*?)\]", block)}
    assert page == rules.DOCS_BY_TYPE


def test_every_icon_the_pages_use_exists():
    drawn = set(re.findall(r"^  (\w+): '", SHARED, re.M))
    files = [*ROOT.glob("customer-app/*.*"), *ROOT.glob("ops-app/*.*"), ROOT / "shared" / "ui.js", ROOT / "shared" / "desk.js", DATABASE]
    pages = "".join(f.read_text(encoding="utf-8") for f in files if f.suffix in (".html", ".js"))
    used = set(re.findall(r"""(?:data-i="|\b(?:icon|tile)\("|\bicon: "|menuLink\([^)]*?, "(?=\w+", on))(\w+)""", pages))
    used |= set(re.findall(r'^  \w+: \["(\w+)", "', DATABASE.read_text(encoding="utf-8"), re.M))  # the tables in the menu
    assert {"database", "terminal", "inbox", "trash"} <= used  # the search above finds them
    assert used - {"logo"} <= drawn


@pytest.mark.parametrize("app, folder", [("customer-app", "customer"), ("ops-app", "ops")])
def test_the_web_image_has_every_file_a_page_loads(app, folder):
    """docker/web/Dockerfile names the files one by one, so a new script is easily forgotten there."""
    page = (ROOT / app / "index.html").read_text(encoding="utf-8")
    image = (ROOT / "docker" / "web" / "Dockerfile").read_text(encoding="utf-8")
    loaded = re.findall(r'<(?:link|script)[^>]+(?:href|src)="([^"]+)"', page)
    assert len(loaded) > 3
    for name in loaded:
        if name.startswith("shared/"):
            assert (ROOT / name).exists(), name
        else:
            assert (ROOT / app / name).exists() and re.search(rf"^COPY .*\b{app}/{re.escape(name)} .*/srv/{folder}/$", image, re.M), name
    assert f"COPY shared/ /srv/{folder}/shared/" in image
