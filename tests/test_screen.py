"""Click through the real screen in Microsoft Edge (the same engine as the app window).

Pictures of each step are saved in out/screens/ for the README and for a human to look at.
"""
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
SHOTS = ROOT / "out" / "screens"

playwright = pytest.importorskip("playwright.sync_api")

from make_test_video import build  # noqa: E402
from takecutter import app, media  # noqa: E402


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    SHOTS.mkdir(parents=True, exist_ok=True)
    folder = tmp_path_factory.mktemp("screen")
    video = folder / "My recording.mp4"
    build(video)
    url = app.serve_for_test()
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        pg = browser.new_page(viewport={"width": 1280, "height": 860}, device_scale_factor=2)
        pg.goto(url)
        pg.video_path = video
        yield pg
        browser.close()


def snap(page, name):
    page.screenshot(path=str(SHOTS / f"{name}.png"))


def test_walk_through_the_screen(page):
    expect = playwright.expect
    expect(page.get_by_text("Drag your video here")).to_be_visible()
    snap(page, "1-start")

    # same call the window makes when a file is dropped on it
    page.evaluate("p => TC.fileChosen(p)", str(page.video_path))
    expect(page.locator("#working")).to_be_visible()
    snap(page, "2-listening")
    expect(page.locator("#review")).to_be_visible(timeout=180_000)
    rows = page.locator("#lines > li")
    expect(rows).to_have_count(4)
    expect(rows.nth(1)).to_contain_text("take 3 of 3")
    expect(page.locator("#summary")).to_contain_text("4 of 4 lines kept")
    page.wait_for_function("document.getElementById('video').readyState >= 2")
    snap(page, "3-review")

    # play the first line: it starts near the line and stops by itself at its end
    rows.nth(0).locator(".play").first.click()
    page.wait_for_timeout(800)
    assert page.evaluate("!document.getElementById('video').paused")
    page.wait_for_function("document.getElementById('video').paused", timeout=10_000)
    stopped = page.evaluate("document.getElementById('video').currentTime")
    assert 4.5 < stopped < 5.3, stopped

    # look at the other takes and switch to take 2
    rows.nth(1).get_by_text("Other takes (2)").click()
    takes = rows.nth(1).locator(".take")
    expect(takes).to_have_count(3)
    expect(takes.nth(2)).to_contain_text("In use")
    snap(page, "4-other-takes")
    takes.nth(1).get_by_text("Use this take").click()
    expect(rows.nth(1)).to_contain_text("take 2 of 3")
    expect(rows.nth(1)).to_contain_text("changed by you")

    # remove the last line, then bring it back
    rows.nth(3).get_by_role("button", name="Remove").click()
    expect(rows.nth(3)).to_have_class(re.compile("removed"))
    expect(page.locator("#summary")).to_contain_text("3 of 4 lines kept")
    rows.nth(3).get_by_role("button", name="Bring back").click()
    expect(page.locator("#summary")).to_contain_text("4 of 4 lines kept")

    # a longer pause makes the finished video longer
    before = page.locator("#summary").inner_text()
    expect(page.locator("#gap-val")).to_have_text("500 ms")
    page.locator("#gap").evaluate("e => { e.value = 1200; e.dispatchEvent(new Event('input')); }")
    expect(page.locator("#gap-val")).to_have_text("1200 ms")
    expect(page.locator("#gap-note")).to_have_text("(200% of the pause in the first version)")
    expect(page.locator("#summary")).not_to_have_text(before)

    # export with the slight zoom
    page.get_by_label("Slight zoom on every other piece").check()
    page.get_by_role("button", name="Export finished video").click()
    expect(page.get_by_text("Done!")).to_be_visible(timeout=120_000)
    snap(page, "5-done")
    out = page.video_path.with_name("My recording - cut.mp4")
    assert out.exists()
    assert media.probe(out)["duration"] > 10
