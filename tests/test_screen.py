"""Click through the real screen in Microsoft Edge (the same engine as the app window).

Pictures of each step are saved in out/screens/ for the README and for a human to look at.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
SHOTS = ROOT / "out" / "screens"

playwright = pytest.importorskip("playwright.sync_api")

from make_test_video import build, make_variant  # noqa: E402
from takecutter import app, media  # noqa: E402


@pytest.fixture(scope="module")
def browser():
    with playwright.sync_playwright() as p:
        b = p.chromium.launch(channel="msedge")
        yield b
        b.close()


@pytest.fixture(scope="module")
def page(browser, tmp_path_factory):
    SHOTS.mkdir(parents=True, exist_ok=True)
    folder = tmp_path_factory.mktemp("screen")
    video = folder / "My recording.mp4"
    build(video)
    url = app.serve_for_test()
    pg = browser.new_page(viewport={"width": 1280, "height": 860}, device_scale_factor=2)
    pg.goto(url)
    pg.video_path = video
    yield pg
    pg.close()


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
    rows.nth(1).get_by_text("Hide other takes").click()

    # ---- the clip timeline ----
    clips = page.locator("#track .clip")
    expect(clips).to_have_count(4)
    page.evaluate("for (const v of document.querySelectorAll('video')) v.playbackRate = 4")

    def played_while(button):
        page.evaluate("window.__played = []")
        button.click()
        expect(button).to_have_class(re.compile("playing"))
        expect(button).not_to_have_class(re.compile("playing"), timeout=30_000)
        return page.evaluate("window.__played"), page.evaluate("state.plan.pieces")

    # "Play all" plays every clip and nothing that was cut
    samples, pieces = played_while(page.locator("#play-all"))
    assert len(samples) > 20
    for t in samples:
        assert any(p["start"] - 0.02 <= t <= p["end"] + 0.15 for p in pieces), (t, pieces)
    for p in pieces:
        assert any(p["start"] <= t <= p["end"] for t in samples), p

    # choose a clip: its line is highlighted in the list
    clips.nth(1).click()
    expect(page.locator("#clip-name")).to_contain_text("Clip 2")
    expect(rows.nth(1)).to_have_class(re.compile("picked"))
    snap(page, "5-timeline")

    # "Hear this pause": the end of clip 2 and the start of clip 3, nothing else
    samples, pieces = played_while(page.locator("#hear-gap"))
    a, b = pieces[1], pieces[2]
    for t in samples:
        assert (a["end"] - 2.05 <= t <= a["end"] + 0.15) or (b["start"] - 0.02 <= t <= b["start"] + 2.15), t
    assert any(t > b["start"] for t in samples) and any(t < a["end"] for t in samples)

    # delete the chosen clip, then undo
    page.get_by_role("button", name="Delete this clip").click()
    expect(clips).to_have_count(3)
    expect(rows.nth(1)).to_have_class(re.compile("removed"))
    expect(page.locator("#summary")).to_contain_text("3 of 4 lines kept")
    page.locator("#undo").click()
    expect(clips).to_have_count(4)
    expect(page.locator("#summary")).to_contain_text("4 of 4 lines kept")
    # the Delete key works too
    clips.nth(3).click()
    page.keyboard.press("Delete")
    expect(clips).to_have_count(3)
    page.keyboard.press("Control+z")
    expect(clips).to_have_count(4)
    # right-click a clip: a small menu with Delete, then the Undo message brings it back
    clips.nth(2).click(button="right")
    expect(page.locator("#ctx")).to_be_visible()
    snap(page, "5b-right-click")
    page.locator("#ctx").get_by_text("Delete this clip").click()
    expect(page.locator("#ctx")).to_be_hidden()
    expect(clips).to_have_count(3)
    expect(page.locator("#toast")).to_contain_text("Clip 3 deleted")
    snap(page, "5c-deleted")
    page.locator("#toast-undo").click()
    expect(clips).to_have_count(4)
    expect(page.locator("#toast")).to_be_hidden()

    # choose several: Ctrl+click adds, Shift+click picks a range, Esc chooses none
    picked = lambda: page.evaluate("pickedList()")  # noqa: E731
    clips.nth(0).click()
    clips.nth(2).click(modifiers=["Control"])
    assert picked() == [0, 2]
    expect(page.locator("#clip-name")).to_contain_text("2 clips chosen")
    clips.nth(3).click(modifiers=["Shift"])
    assert picked() == [2, 3]
    page.keyboard.press("Escape")
    assert picked() == []
    # drag across clips 2 and 3 to choose both, then delete them in one go - one Undo brings both back
    b1, b2 = clips.nth(1).bounding_box(), clips.nth(2).bounding_box()
    page.mouse.move(b1["x"] + 12, b1["y"] + 12)
    page.mouse.down()
    page.mouse.move(b2["x"] + 30, b2["y"] + b2["height"] - 12, steps=8)
    page.mouse.up()
    assert picked() == [1, 2]
    # ...or drag straight along the dotted strip above the clips (it doesn't need to touch them)
    page.keyboard.press("Escape")
    band = page.locator("#band").bounding_box()
    b0, b3 = clips.nth(0).bounding_box(), clips.nth(3).bounding_box()
    assert band["height"] >= 28 and band["y"] + band["height"] <= b0["y"]
    page.mouse.move(b1["x"] + 20, band["y"] + band["height"] / 2)
    page.mouse.down()
    page.mouse.move(b3["x"] + 10, band["y"] + band["height"] / 2, steps=8)
    expect(page.locator("#lasso")).to_be_visible()
    page.mouse.up()
    assert picked() == [1, 2, 3]
    # ...and the strip below the clips works the same
    page.keyboard.press("Escape")
    low = b0["y"] + b0["height"] + 4
    page.mouse.move(b0["x"] + 10, low)
    page.mouse.down()
    page.mouse.move(b1["x"] + 10, low, steps=6)
    page.mouse.up()
    assert picked() == [0, 1]
    page.keyboard.press("Escape")
    page.mouse.move(b1["x"] + 12, b1["y"] + 12)
    page.mouse.down()
    page.mouse.move(b2["x"] + 30, b2["y"] + b2["height"] - 12, steps=8)
    page.mouse.up()
    assert picked() == [1, 2]
    snap(page, "5d-chosen")
    page.get_by_role("button", name="Delete 2 clips").click()
    expect(clips).to_have_count(2)
    expect(page.locator("#toast")).to_contain_text("2 clips deleted")
    expect(page.locator("#summary")).to_contain_text("2 of 4 lines kept")
    page.locator("#undo").click()
    expect(clips).to_have_count(4)
    expect(page.locator("#summary")).to_contain_text("4 of 4 lines kept")
    assert picked() == [1, 2]
    # Ctrl+A chooses every clip
    page.keyboard.press("Escape")
    page.keyboard.press("Control+a")
    assert picked() == [0, 1, 2, 3]
    page.keyboard.press("Escape")

    # a removed line can be deleted for good; Undo brings it back
    rows.nth(3).get_by_role("button", name="Remove").click()
    rows.nth(3).get_by_role("button", name="Delete for good").click()
    expect(rows).to_have_count(3)
    expect(page.locator("#summary")).to_contain_text("3 of 3 lines kept")
    page.locator("#toast-undo").click()
    expect(rows).to_have_count(4)
    expect(rows.nth(3)).to_have_class(re.compile("removed"))
    rows.nth(3).get_by_role("button", name="Bring back").click()
    expect(clips).to_have_count(4)

    # the timeline can be made smaller and bigger again, and the choice is remembered
    tall = page.locator(".timeline").bounding_box()["height"]
    page.get_by_role("button", name="▾ Smaller").click()
    assert page.locator(".timeline").bounding_box()["height"] < tall - 30
    assert page.evaluate("localStorage.getItem('tc-timeline-small')") == "1"
    snap(page, "5e-small-timeline")
    page.get_by_role("button", name="▴ Bigger").click()
    assert abs(page.locator(".timeline").bounding_box()["height"] - tall) < 2
    # drag the timeline's top edge up: more room above and below the clips, remembered for next time
    grip = page.locator("#tl-grip").bounding_box()
    band_h = page.locator("#band").bounding_box()["height"]
    page.mouse.move(grip["x"] + grip["width"] / 2, grip["y"] + grip["height"] / 2)
    page.mouse.down()
    page.mouse.move(grip["x"] + grip["width"] / 2, grip["y"] + grip["height"] / 2 - 120, steps=6)
    page.mouse.up()
    assert abs(page.locator(".timeline").bounding_box()["height"] - (tall + 120)) < 4
    assert page.locator("#band").bounding_box()["height"] > band_h + 50
    assert page.evaluate("localStorage.getItem('tc-timeline-extra')") == "120"
    snap(page, "5e2-taller-timeline")
    # it can't swallow the whole window
    page.evaluate("setTimelineExtra(5000)")
    assert page.locator(".side").bounding_box()["height"] >= 215
    page.evaluate("setTimelineExtra(0)")
    assert abs(page.locator(".timeline").bounding_box()["height"] - tall) < 2

    # ---- the sound wave on the clips, and zooming the timeline ----
    page.wait_for_function("[...document.querySelectorAll('.clip canvas.wave')].every(c => c.width > 0)")
    assert page.locator(".clip canvas.wave").count() == clips.count()
    # louder where you speak than in the pauses between lines (the wave is the real sound)
    loud = page.evaluate("""() => {
      const mean = (a, b) => { let s = 0, n = 0; for (let k = Math.floor(a / state.waveStep); k < b / state.waveStep; k++) { s += state.wave[k]; n++; } return s / Math.max(1, n); };
      const t = state.data.lines.map(l => l.takes[l.chosen]);
      const speech = t.map(x => mean(x.start + 0.2, x.end - 0.2));
      const quiet = t.slice(1).map((x, i) => mean(t[i].end + 0.3, x.start - 0.3)).filter(v => !isNaN(v));
      return [Math.min(...speech), Math.max(...quiet)];
    }""")
    assert loud[0] > loud[1] * 1.5, loud
    # the drawing has bars in it (something was painted)
    assert page.evaluate("""() => { const c = document.querySelector('.clip canvas.wave');
      const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
      let n = 0; for (let i = 3; i < d.length; i += 4) if (d[i] > 0) n++; return n / (c.width * c.height); }""") > 0.05
    fit_pps = page.evaluate("state.pxPerSec")
    page.locator("#zoom-in").click()
    assert abs(page.evaluate("state.pxPerSec") / fit_pps - 1.6) < 0.01
    # Ctrl + mouse wheel zooms around the mouse: the moment under the pointer stays under it
    c2 = clips.nth(1).bounding_box()
    mx = c2["x"] + c2["width"] * 0.4
    page.mouse.move(mx, c2["y"] + 20)
    under = page.evaluate(f"xToTime({mx} - $('track').getBoundingClientRect().left + $('track').scrollLeft)")
    page.keyboard.down("Control")
    page.mouse.wheel(0, -600)
    page.keyboard.up("Control")
    page.wait_for_timeout(200)
    assert page.evaluate("state.zoom") > 2.5
    after = page.evaluate(f"xToTime({mx} - $('track').getBoundingClientRect().left + $('track').scrollLeft)")
    assert abs(after - under) < 0.05, (under, after)
    snap(page, "5e3-sound-wave-zoomed")
    # trimming while zoomed in: the edge moves by pixels / (pixels per second)
    page.evaluate("setZoom(4)")
    page.evaluate("$('track').scrollLeft = 0")
    start0 = page.evaluate("state.plan.pieces[0].start")
    pps = page.evaluate("state.pxPerSec")
    b0 = clips.nth(0).bounding_box()
    page.mouse.move(b0["x"] + 3, b0["y"] + b0["height"] / 2)
    page.mouse.down()
    page.mouse.move(b0["x"] + 3 + 80, b0["y"] + b0["height"] / 2, steps=8)
    page.mouse.up()
    page.wait_for_function(f"state.plan.pieces[0].start > {start0 + 0.01}")
    moved = page.evaluate("state.plan.pieces[0].start") - start0
    assert abs(moved - 80 / pps) < 1 / 30 + 0.01, (moved, 80 / pps)   # within a picture frame
    page.keyboard.press("Control+z")
    page.wait_for_function(f"state.plan.pieces[0].start === {start0}")
    page.locator("#zoom-fit").click()
    assert page.evaluate("state.zoom") == 1 and abs(page.evaluate("state.pxPerSec") - fit_pps) < 1e-6
    expect(page.locator("#zoom-fit")).to_be_disabled()

    # ---- the red line: Play pauses and carries on where it stopped ----
    play_btn = page.locator("#play-all")
    play_btn.click()
    expect(play_btn).to_contain_text("Pause")
    page.wait_for_function("state.head > 3")
    play_btn.click()
    expect(play_btn).to_contain_text("Play")
    paused_at = page.evaluate("state.head")
    page.wait_for_timeout(400)
    assert page.evaluate("state.head") == paused_at
    page.evaluate("window.__played = []")
    play_btn.click()
    page.wait_for_timeout(300)
    play_btn.click()
    where = page.evaluate(f"locate({paused_at})")
    assert abs(page.evaluate("window.__played[0]") - where["src"]) < 0.25   # not back at the start
    # the ⏮ Start button goes back to the start
    page.locator("#to-start").click()
    assert page.evaluate("state.head") == 0
    assert page.evaluate("$('track').scrollLeft") == 0
    # the space bar plays and pauses, even right after another button was clicked
    clips.nth(0).click()
    page.locator("#clip-delete").focus()
    page.keyboard.press(" ")
    page.wait_for_function("play.segs !== null && state.head > 0.2")
    expect(play_btn).to_contain_text("Pause")
    page.keyboard.press(" ")
    expect(play_btn).to_contain_text("Play")
    expect(clips).to_have_count(4)        # the focused Delete button was not pressed
    page.locator("#voice").focus()
    page.keyboard.press(" ")
    page.wait_for_function("play.segs !== null")
    page.keyboard.press(" ")
    assert not page.locator("#voice").is_checked()   # nor was the switch
    page.keyboard.press("End")
    assert abs(page.evaluate("state.head - state.plan.total")) < 1e-6
    page.keyboard.press("Home")
    assert page.evaluate("state.head") == 0
    page.keyboard.press("Escape")
    # click the strip above the clips: the red line jumps there and the picture follows
    c3, ruler = clips.nth(2).bounding_box(), page.locator("#ruler").bounding_box()
    page.mouse.click(c3["x"] + c3["width"] / 2, ruler["y"] + ruler["height"] / 2)
    at = page.evaluate("locate(state.head)")
    assert at["i"] == 2
    p3 = page.evaluate("state.plan.pieces[2]")
    assert abs(at["src"] - (p3["start"] + p3["end"]) / 2) < 0.4
    assert abs(page.evaluate("document.querySelector('#screenbox video.active').currentTime") - at["src"]) < 0.1
    # ...or drag the red line itself
    knob = page.locator("#ph-knob").bounding_box()
    page.mouse.move(knob["x"] + 8, knob["y"] + 8)
    page.mouse.down()
    c2 = clips.nth(1).bounding_box()
    page.mouse.move(c2["x"] + 10, knob["y"] + 8, steps=6)
    page.mouse.up()
    assert page.evaluate("locate(state.head).i") == 1

    # ---- split a clip where the red line is, cut out one part, and undo ----
    before = page.evaluate("state.plan.pieces")
    page.mouse.click(c3["x"] + c3["width"] / 2, ruler["y"] + ruler["height"] / 2)
    page.keyboard.press("s")
    expect(clips).to_have_count(5)
    snap(page, "5f-split")
    expect(page.locator("#clip-name")).to_contain_text("Clip 4")
    page.keyboard.press("Delete")
    expect(clips).to_have_count(4)
    expect(page.locator("#summary")).to_contain_text("4 of 4 lines kept")   # part of a line, not the line
    cut = page.evaluate("state.plan.pieces[2]")
    assert cut["start"] == before[2]["start"] and cut["end"] < before[2]["end"] - 0.5
    page.keyboard.press("Control+z")
    page.keyboard.press("Control+z")
    page.wait_for_function(f"JSON.stringify(state.plan.pieces.map(p => [p.start, p.end])) === '{[[p['start'], p['end']] for p in before]}'.replace(/ /g, '')")

    # ---- trim: drag the left edge of clip 1 to cut off its start ----
    c1 = clips.nth(0).bounding_box()
    page.mouse.move(c1["x"] + 3, c1["y"] + c1["height"] / 2)
    page.mouse.down()
    page.mouse.move(c1["x"] + 45, c1["y"] + c1["height"] / 2, steps=6)
    expect(page.locator("#trim-tip")).to_contain_text("Cutting")
    page.mouse.up()
    page.wait_for_function(f"state.plan.pieces[0].start > {before[0]['start'] + 0.15}")
    assert page.evaluate("state.edits.removed.length") == 1
    page.keyboard.press("Control+z")
    page.wait_for_function(f"state.plan.pieces[0].start === {before[0]['start']}")

    # ---- a bigger video ----
    small_w = page.locator("#screenbox").bounding_box()["width"]
    page.locator("#grow").click()
    expect(page.locator("#grow")).to_have_text("⤡ Smaller video")
    assert page.locator("#screenbox").bounding_box()["width"] > small_w + 100
    snap(page, "5g-bigger-video")
    page.locator("#grow").click()
    assert abs(page.locator("#screenbox").bounding_box()["width"] - small_w) < 2
    # an upright phone video: Bigger makes the picture itself taller, not just the side wider
    page.evaluate("window.__ratio = videoRatio; videoRatio = () => 9 / 16; sizeVideo()")
    upright_h = page.locator("#screenbox").bounding_box()["height"]
    page.locator("#grow").click()
    big = page.locator("#screenbox").bounding_box()
    assert big["height"] > upright_h * 1.2
    assert abs(big["width"] / big["height"] - 9 / 16) < 0.01
    grow = page.locator("#grow").bounding_box()   # the button stays on the video
    assert big["x"] <= grow["x"] and grow["x"] + grow["width"] <= big["x"] + big["width"] + 1
    assert big["y"] <= grow["y"] <= big["y"] + 40
    snap(page, "5h-bigger-upright-video")
    page.locator("#grow").click()
    page.evaluate("videoRatio = window.__ratio; sizeVideo()")

    # a longer pause makes the finished video longer
    before = page.locator("#summary").inner_text()
    expect(page.locator("#gap-val")).to_have_text("60 ms")
    expect(page.locator("#gap-note")).to_have_text("(the usual setting)")
    page.locator("#gap").evaluate("e => { e.value = 10; e.dispatchEvent(new Event('input')); }")
    expect(page.locator("#gap-val")).to_have_text("10 ms")
    expect(page.locator("#gap-note")).to_contain_text("very tight")
    page.wait_for_function("state.gap === 0.01")
    page.locator("#gap").evaluate("e => { e.value = 1200; e.dispatchEvent(new Event('input')); }")
    expect(page.locator("#gap-val")).to_have_text("1200 ms")
    expect(page.locator("#summary")).not_to_have_text(before)

    # ---- camera moves ----
    # the test picture has no face: Mix leaves everything as filmed and says why
    page.keyboard.press("Escape")
    page.locator("#mix").click()
    expect(page.locator("#toast-text")).to_contain_text("wasn't found")
    assert page.evaluate("state.plan.pieces.every(p => p.look.name === 'none')")
    # aim every clip at a spot (no clips chosen = all clips), then mix
    page.locator("#aim").click()
    sb = page.locator("#screenbox").bounding_box()
    page.mouse.click(sb["x"] + sb["width"] * 0.5, sb["y"] + sb["height"] * 0.4)
    page.wait_for_function("state.plan.pieces.every(p => p.face.how === 'you')")
    page.locator("#mix").click()
    expect(page.locator("#shuffle")).to_be_visible()
    page.wait_for_function("state.plan.pieces.some(p => p.look.name !== 'none')")
    looks_now = page.evaluate("state.plan.pieces.map(p => p.look.name)")
    assert looks_now[0] == "none" and all(a != b for a, b in zip(looks_now, looks_now[1:]))
    assert page.locator(".clip-look").count() == sum(n != "none" for n in looks_now)
    snap(page, "8a-mixed-looks")
    # the preview zooms exactly as the export will, while playing
    zoomed = next(i for i, n in enumerate(looks_now) if n != "none")
    page.evaluate(f"seekTo(offsets()[{zoomed}] + 0.3)")
    page.locator("#play-all").click()
    page.wait_for_timeout(500)
    got = page.evaluate("""() => {
      const m = players().find(x => x.classList.contains('active'));
      const at = locate(state.head), p = state.plan.pieces[at.i];
      return { i: at.i, css: m.style.transform, origin: m.style.transformOrigin,
               want: zoomAt(p.look, m.currentTime - p.start), look: p.look };
    }""")
    page.locator("#play-all").click()
    if got["look"]["name"] != "none":
        z = float(got["css"].split("(")[1].rstrip(")"))
        assert abs(z - got["want"]) < 0.02
        assert got["origin"].startswith(f"{got['look']['ax'] * 100:.0f}") or got["origin"].startswith(f"{got['look']['ax'] * 100}")
    snap(page, "8b-zoomed-preview")
    page.locator("#shuffle").click()
    page.wait_for_function("old => JSON.stringify(state.plan.pieces.map(p => p.look.name)) !== old",
                           arg=json.dumps(looks_now, separators=(",", ":")))
    # one clip: choose a look from the list, then your own zoom
    clips.nth(1).click()
    expect(page.locator("#look-for")).to_have_text("Clip 2:")
    page.locator("#look-pick").select_option("close")
    page.wait_for_function("state.plan.pieces[1].look.name === 'close'")
    assert page.evaluate("state.plan.pieces[1].look.z1") == 1.18
    page.locator("#look-zoom").evaluate("e => { e.value = 130; e.dispatchEvent(new Event('input')); e.dispatchEvent(new Event('change')); }")
    page.wait_for_function("state.plan.pieces[1].look.z1 === 1.3")
    # the slider sets how deep the chosen look goes (it stays a close-up)
    expect(clips.nth(1).locator(".clip-look")).to_have_text("🔍 Close-up 130%")
    page.locator("#look-zoom").evaluate("e => { e.value = 200; e.dispatchEvent(new Event('input')); e.dispatchEvent(new Event('change')); }")
    page.wait_for_function("state.plan.pieces[1].look.z1 === 2")
    # keep zooms matched: every zoomed clip gets the one close-up, and one slider moves them all
    page.keyboard.press("Escape")
    page.locator("#mix").click()
    page.wait_for_function("state.plan.pieces.some(p => p.look.name !== 'none')")
    page.locator("#matched").check()
    page.wait_for_function("state.plan.pieces.every(p => p.look.name === 'none' || p.look.z1 === 1.18)")
    expect(page.locator("#zoom-label")).to_have_text("Close-ups")
    page.locator("#look-zoom").evaluate("e => { e.value = 140; e.dispatchEvent(new Event('input')); e.dispatchEvent(new Event('change')); }")
    page.wait_for_function("state.plan.pieces.every(p => p.look.name === 'none' || p.look.z1 === 1.4)")
    page.locator("#shuffle").click()
    page.wait_for_function("state.plan.pieces.some(p => p.look.name !== 'none')")
    zs = page.evaluate("state.plan.pieces.map(p => p.look.z1)")
    assert set(zs) <= {1, 1.4} and zs[0] == 1
    assert all(not (a == b == 1.4) for a, b in zip(zs, zs[1:]))
    snap(page, "8b2-matched-zooms")
    # one clip back to as filmed, then to the close-up, from the list
    clips.nth(1).click()
    page.locator("#look-pick").select_option("none")
    page.wait_for_function("state.plan.pieces[1].look.name === 'none'")
    page.locator("#look-pick").select_option("match")
    page.wait_for_function("state.plan.pieces[1].look.z1 === 1.4")
    page.locator("#matched").uncheck()
    expect(page.locator("#zoom-label")).to_have_text("Zoom depth")
    # aim: click a spot in the picture
    expect(page.locator("#face-dot")).to_be_visible()
    page.locator("#aim").click()
    box = page.locator("#screenbox").bounding_box()
    page.mouse.click(box["x"] + box["width"] * 0.25, box["y"] + box["height"] * 0.3)
    page.wait_for_function("Math.abs(state.plan.pieces[1].face.x - 0.25) < 0.01")
    face = page.evaluate("state.plan.pieces[1].face")
    assert abs(face["x"] - 0.25) < 0.01 and abs(face["y"] - 0.3) < 0.01
    assert abs(page.evaluate("state.plan.pieces[1].look.ax") - 0.25) < 0.01
    snap(page, "8c-aimed")
    page.locator("#aim-auto").click()
    page.wait_for_function("state.plan.pieces[1].face.how !== 'you'")
    page.keyboard.press("Control+z")
    page.wait_for_function("state.plan.pieces[1].face.how === 'you'")
    # reset all, then export with a mix
    page.locator("#looks-reset").click()
    page.wait_for_function("state.plan.pieces.every(p => p.look.name === 'none')")
    page.locator("#mix").click()
    page.wait_for_function("state.plan.pieces.some(p => p.look.name !== 'none')")
    # ---- captions: shown on the preview, the same size and place as in the export ----
    page.get_by_label("Add captions").check()
    expect(page.locator("#cap-tools")).to_be_visible()
    page.evaluate("seekTo(1.2)")
    expect(page.locator("#caption")).to_be_visible()
    first = page.evaluate("state.capData.events[0]")
    assert len(first["words"]) <= 3
    # the caption fonts really load in the window (not a stand-in font)
    assert page.evaluate("document.fonts.check('40px \"TC Poppins ExtraBold\"') && document.fonts.check('40px \"TC Anton\"')")
    assert page.evaluate("[...document.fonts].filter(f => f.family.startsWith('TC ') || f.family.startsWith('\"TC ')).every(f => f.status === 'loaded')")
    shown = page.locator("#caption").inner_text()
    assert shown == shown.upper()           # Bold pop: capitals
    page.locator("#screenbox").screenshot(path=str(SHOTS / "10a-captions-pop-video.png"))
    snap(page, "10a-captions-pop")
    page.locator("#cap-style button", has_text="Clean").click()
    page.wait_for_function("state.capData.options.style === 'clean'")
    page.evaluate("seekTo(1.2)")
    page.locator("#screenbox").screenshot(path=str(SHOTS / "10b-captions-clean-video.png"))
    snap(page, "10b-captions-clean")
    page.locator("#cap-font").select_option("Anton")
    page.locator("#cap-color").evaluate("e => { e.value = '#ffe234'; e.dispatchEvent(new Event('input')); }")
    page.locator("#cap-pos").select_option("top")
    page.wait_for_function("state.capData.options.font === 'Anton' && state.capData.layout.align === 8")
    page.evaluate("seekTo(1.2)")
    assert "Anton" in page.locator("#caption").evaluate("e => e.style.fontFamily")
    page.locator("#screenbox").screenshot(path=str(SHOTS / "10c-captions-custom-video.png"))
    snap(page, "10c-captions-custom")
    # correct a heard word on line 1: the caption uses it
    row = page.locator(".row").first
    row.locator(".edit-text").click()
    page.locator(".text-input").fill("Welcome to this short video about growing tomatoes at home, friends")
    page.keyboard.press("Enter")
    page.wait_for_function("state.capData.events.some(e => e.text.includes('friends'))")
    expect(page.locator(".row").first.locator(".text")).to_contain_text("friends")
    page.locator("#cap-style button", has_text="Bold pop").click()
    page.wait_for_function("state.capData.options.style === 'pop'")

    # ---- clear, even voice: heard in the preview, and in the export ----
    page.get_by_label("Make my voice clear and even").check()
    expect(page.locator("#voice-note")).to_contain_text("On:", timeout=60_000)
    gain = page.evaluate("state.voiceGain")
    assert page.evaluate("sound.wet.gain.value") == 1 and page.evaluate("sound.dry.gain.value") == 0
    assert abs(page.evaluate("sound.level.gain.value") - 2 * 10 ** (gain / 20)) < 1e-3
    snap(page, "9-clear-voice")

    # ---- upright copy (the test video is sideways, so the choice is offered) ----
    expect(page.locator("#upright-box")).to_be_visible()
    page.get_by_label("Also make an upright copy (TikTok, Shorts, Reels)").check()
    expect(page.locator("#tall")).to_be_visible()
    page.locator("#screenbox").screenshot(path=str(SHOTS / "12-upright-frame.png"))

    page.get_by_role("button", name="Export finished video").click()
    expect(page.get_by_text("Done!")).to_be_visible(timeout=240_000)
    expect(page.locator("#ov-text")).to_contain_text("Upright copy")
    snap(page, "6-done")
    tall = media.probe(page.video_path.with_name("My recording - cut (upright).mp4"))
    assert tall["height"] > tall["width"] and abs(tall["width"] / tall["height"] - 9 / 16) < 0.01
    out = page.video_path.with_name("My recording - cut.mp4")
    assert out.exists()
    assert media.probe(out)["duration"] > 10
    # the preview and the export side by side at a few moments (captions + camera moves)
    from PIL import Image
    page.evaluate("$('grow').style.visibility = 'hidden'; $('face-dot').style.visibility = 'hidden'")
    pairs = []
    for t in page.evaluate("state.capData.events.slice(0, 9).filter((e, i) => i % 4 === 1).map(e => (e.start + e.end) / 2)"):
        page.evaluate(f"seekTo({t})")
        page.wait_for_function(f"Math.abs(document.querySelector('#screenbox video.active').currentTime - locate({t}).src) < 0.05 && !document.querySelector('#screenbox video.active').seeking")
        page.wait_for_timeout(150)
        shot = SHOTS / f"cmp-preview-{t:.2f}.png"
        page.locator("#screenbox").screenshot(path=str(shot))
        frame = SHOTS / f"cmp-export-{t:.2f}.png"
        subprocess.run([media.tool("ffmpeg"), "-v", "error", "-y", "-ss", f"{t:.3f}", "-i", str(out), "-frames:v", "1", str(frame)], check=True)
        a = Image.open(shot).convert("RGB")
        b = Image.open(frame).convert("RGB").resize(a.size)
        pair = Image.new("RGB", (a.width * 2 + 8, a.height), "white")
        pair.paste(a, (0, 0)); pair.paste(b, (a.width + 8, 0))
        pairs.append(pair)
    sheet = Image.new("RGB", (pairs[0].width, sum(p.height + 8 for p in pairs)), "white")
    y = 0
    for p_ in pairs:
        sheet.paste(p_, (0, y)); y += p_.height + 8
    sheet.save(SHOTS / "11-preview-vs-export.png")
    page.evaluate("$('grow').style.visibility = ''; $('face-dot').style.visibility = ''")

    srt = out.with_suffix(".srt").read_text(encoding="utf-8")
    assert srt.startswith("1\n00:00:0") and "friends" in srt
    from test_voice import loudness
    i, peak = loudness(out)
    # the robot test voice has unnaturally sharp peaks, so loudnorm stops a little short (a real
    # recording lands within 0.1 dB: checked on a 5-minute iPhone video, -13.9 LUFS)
    assert abs(i + 14) <= 1.75 and peak <= -0.5, (i, peak)


def test_iphone_video_gets_a_preview_picture(page, tmp_path):
    """iPhone HEVC video. On a PC that can show it (like this one, with Microsoft's HEVC add-on),
    the window plays the original. On a PC that can't, the app plays the sound at first, then
    switches to a small preview copy by itself. Either way the export uses the original."""
    base = tmp_path / "base.mp4"
    info = build(base)
    iphone = make_variant("iphone", base, info["duration"], tmp_path)
    expect = playwright.expect

    def open_video():
        page.reload()  # one page only: a second open page would take the app's messages
        page.evaluate("p => TC.fileChosen(p)", str(iphone))
        expect(page.locator("#review")).to_be_visible(timeout=180_000)

    # 1) this PC: whatever it can do, the picture must show, upright
    open_video()
    page.wait_for_function("['original', 'ready'].includes(state.preview) && $('video').readyState >= 2",
                           timeout=60_000)
    assert page.evaluate("$('video').videoWidth < $('video').videoHeight")

    # 2) pretend this PC can't play HEVC: the original video is refused
    page.route(re.compile(r"/video\?"), lambda route: route.abort())
    open_video()
    page.wait_for_function("$('video').src.includes('preview.mp4') && $('video').readyState >= 2",
                           timeout=90_000)
    assert page.evaluate("state.preview") == "ready"
    assert page.evaluate("[$('video').videoWidth, $('video').videoHeight]") == [540, 960]
    expect(page.locator("#audio-note")).to_be_hidden()
    expect(page.locator("#screenbox")).to_be_visible()
    page.screenshot(path=str(SHOTS / "7-iphone.png"))
    page.unroute(re.compile(r"/video\?"))

    page.get_by_role("button", name="Export finished video").click()
    expect(page.get_by_text("Done!")).to_be_visible(timeout=180_000)
    out = media.probe(iphone.with_name("iphone - cut.mov"))
    assert out["vcodec"] == "hevc" and out["hdr"] and (out["width"], out["height"]) == (1080, 1920)


def test_update_screens(browser, page, tmp_path, monkeypatch):
    """Check for updates -> new version offered -> downloaded and fingerprint-checked; plus the other answers."""
    page.goto("about:blank")  # the walk-through page would otherwise pick up this page's messages
    import hashlib
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from takecutter import update

    expect = playwright.expect
    fake = b"pretend installer " * 200_000
    routes = {}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            body = routes.get(self.path)
            if body is None:
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    monkeypatch.setenv("TAKE_CUTTER_UPDATE_FEED", base + "/releases")
    monkeypatch.setattr(update, "FEED", base + "/releases")
    monkeypatch.setattr(update, "FOLDER", tmp_path / "dl")

    def feed(data):
        routes["/f/Take-Cutter-Setup-9.0.0.exe"] = data
        routes["/releases"] = json.dumps([{"tag_name": "v9.0.0", "draft": False, "html_url": "x", "assets": [{
            "name": "Take-Cutter-Setup-9.0.0.exe", "size": len(fake), "browser_download_url": base + "/f/Take-Cutter-Setup-9.0.0.exe",
            "digest": "sha256:" + hashlib.sha256(fake).hexdigest()}]}]).encode()

    pg = browser.new_page(viewport={"width": 1280, "height": 860}, device_scale_factor=2)
    try:
        pg.goto(app.serve_for_test())
        expect(pg.locator("#version")).to_have_text(f"Take Cutter {app.__version__}")

        # no internet / GitHub not answering
        pg.get_by_role("button", name="Check for updates").click()
        expect(pg.locator("#ov-msg")).to_have_text("Couldn't check")
        pg.locator("#ov-buttons").get_by_role("button", name="Close").click()

        # a newer version: offered in a message and in the bar at the top
        feed(fake)
        pg.get_by_role("button", name="Check for updates").click()
        expect(pg.locator("#ov-msg")).to_have_text("Take Cutter 9.0.0 is ready")
        expect(pg.locator("#update-bar")).to_be_visible()
        snap(pg, "13-update-offered")
        pg.locator("#ov-buttons").get_by_role("button", name="Update now").click()
        expect(pg.locator("#ov-msg")).to_have_text("Update downloaded and checked", timeout=60_000)
        assert (tmp_path / "dl" / "Take-Cutter-Setup-9.0.0.exe").read_bytes() == fake
        pg.locator("#ov-buttons").get_by_role("button", name="Close").click()

        # damaged or swapped on the way: refused, nothing left behind
        (tmp_path / "dl" / "Take-Cutter-Setup-9.0.0.exe").unlink()
        feed(fake[:-1] + b"X")
        pg.locator("#update-bar").get_by_role("button", name="Update now").click()
        expect(pg.locator("#ov-msg")).to_have_text("The update didn't work", timeout=60_000)
        expect(pg.locator("#ov-text")).to_contain_text("doesn't match")
        snap(pg, "14-update-refused")
        assert not list((tmp_path / "dl").iterdir())
        pg.locator("#ov-buttons").get_by_role("button", name="Close").click()

        # already the newest
        monkeypatch.setattr(update, "__version__", "9.0.0")
        pg.get_by_role("button", name="Check for updates").click()
        expect(pg.locator("#ov-msg")).to_have_text("You're up to date")
    finally:
        pg.close()
        srv.shutdown()


def test_saved_work_and_remembered_settings(browser, page, tmp_path):
    """Close the app (here: a fresh page) and open the same video again: the edit is all there.
    A new video starts with your usual settings, but the pause is back at 60 ms."""
    page.goto("about:blank")  # the walk-through page would otherwise pick up this page's messages
    expect = playwright.expect
    video, other = tmp_path / "Saved talk.mp4", tmp_path / "Next talk.mp4"
    build(video)
    build(other)
    url = app.serve_for_test()

    def open_video(pg, path):
        pg.goto(url)
        pg.evaluate("p => TC.fileChosen(p)", str(path))
        expect(pg.locator("#review")).to_be_visible(timeout=180_000)
        pg.wait_for_function("state.plan.pieces.length > 0 && !state.restoring")

    pg = browser.new_page(viewport={"width": 1280, "height": 860})
    open_video(pg, video)
    rows = pg.locator("#lines > li")
    rows.nth(1).get_by_role("button", name="Remove").click()
    pg.locator("#gap").evaluate("e => { e.value = 300; e.dispatchEvent(new Event('input')); }")
    pg.locator("#cap-on").check()
    pg.locator("#cap-style button[data-style=clean]").click()
    pg.locator("#cap-font").select_option("Bebas Neue")
    pg.locator("#voice").check()
    expect(pg.locator("#voice-note")).to_contain_text("On:", timeout=60_000)
    pg.evaluate("setTimelineExtra(80)")
    pg.evaluate("seekTo(4)")
    pg.locator("#gap").evaluate("e => e.dispatchEvent(new Event('input'))")   # a last change, so the red line is saved too
    pg.wait_for_timeout(1500)   # saved a second after the last change
    pg.close()

    # "the app was closed": a fresh page, the same video again
    pg = browser.new_page(viewport={"width": 1280, "height": 860})
    t0 = __import__("time").time()
    open_video(pg, video)
    assert __import__("time").time() - t0 < 20       # no listening this time
    expect(pg.locator("#toast-text")).to_contain_text("Welcome back")
    expect(pg.locator("#toast-undo")).to_have_text("Start over")
    rows = pg.locator("#lines > li")
    expect(rows.nth(1)).to_have_class(re.compile("removed"))
    expect(pg.locator("#gap-val")).to_have_text("300 ms")
    assert pg.locator("#cap-on").is_checked() and pg.evaluate("state.cap.style") == "clean"
    assert pg.evaluate("state.cap.font") == "Bebas Neue"
    assert pg.locator("#voice").is_checked()
    pg.wait_for_function("Math.abs(state.head - 4) < 0.05")
    snap(pg, "9a-welcome-back")
    # Start over: the app's own cut again (settings stay), and Undo brings the edit back
    pg.locator("#toast-undo").click()
    pg.get_by_role("button", name="Start over").last.click()
    expect(rows.nth(1)).not_to_have_class(re.compile("removed"))
    assert pg.locator("#cap-on").is_checked()
    pg.locator("#undo").click()
    expect(rows.nth(1)).to_have_class(re.compile("removed"))
    pg.close()

    # a new video: your usual settings are on, the pause is the usual 60 ms, nothing is "back"
    pg = browser.new_page(viewport={"width": 1280, "height": 860})
    open_video(pg, other)
    expect(pg.locator("#gap-val")).to_have_text("60 ms")
    assert pg.locator("#cap-on").is_checked() and pg.evaluate("state.cap.style") == "clean"
    assert pg.evaluate("state.cap.font") == "Bebas Neue"
    assert pg.locator("#voice").is_checked()
    assert pg.evaluate("state.tlExtra") == 80          # the taller timeline survived "closing the app" too
    expect(pg.locator("#lines > li").nth(1)).not_to_have_class(re.compile("removed"))
    assert "Welcome back" not in (pg.locator("#toast-text").text_content() or "")
    pg.close()


def test_right_click_zoom_menu(browser, tmp_path):
    """Right-click a clip: choose any camera move and its depth there, and see it in the picture."""
    expect = playwright.expect
    video = tmp_path / "Zoom talk.mp4"
    build(video)
    pg = browser.new_page(viewport={"width": 1280, "height": 860})
    pg.goto(app.serve_for_test())
    pg.evaluate("p => TC.fileChosen(p)", str(video))
    expect(pg.locator("#review")).to_be_visible(timeout=180_000)
    pg.wait_for_function("state.plan.pieces.length > 2 && !state.restoring")
    clips = pg.locator("#lane .clip")
    key = pg.evaluate("state.plan.pieces[1].key")
    look = lambda: pg.evaluate(f"state.looks['{key}'] || {{}}")  # noqa: E731

    clips.nth(1).click(button="right")
    menu = pg.locator("#ctx")
    expect(menu).to_be_visible()
    expect(pg.locator("#ctx-zoom-for")).to_have_text("Zoom for this clip")
    # every camera move is in the list
    names = pg.evaluate("[...$('ctx-look').options].filter(o => !o.hidden).map(o => o.value)")
    for n in ("none", "slight", "close", "side_l", "side_r", "push", "pull", "punch", "popout", "jump",
              "breathe", "drift_r", "drift_l", "drift_u", "drift_d"):
        assert n in names, (n, names)
    # the whole menu fits in the window
    box = menu.bounding_box()
    assert box["y"] >= 0 and box["y"] + box["height"] <= 860 and box["x"] + box["width"] <= 1280

    pg.locator("#ctx-look").select_option("push")
    pg.wait_for_function(f"state.plan.pieces[1].look.name === 'push'")
    expect(menu).to_be_visible()                       # stays open, so you can set the depth next
    expect(pg.locator("#ctx-depth-val")).to_have_text("110%")
    pg.locator("#ctx-depth").evaluate("e => { e.value = 140; e.dispatchEvent(new Event('input')); e.dispatchEvent(new Event('change')); }")
    pg.wait_for_function("state.plan.pieces[1].look.depth === 1.4")
    assert look()["look"] == "push" and look()["depth"] == 1.4
    expect(pg.locator("#look-zoom-val")).to_have_text("140%")   # the tools beside the video agree
    expect(pg.locator("#ctx-undo")).to_be_enabled()            # and the menu's own Undo can undo it
    # the timeline's buttons all fit in the window (none cut off at the right edge)
    for sel in ("#tl-size", "#undo", "#zoom-in", "#clip-clear"):
        b = pg.locator(sel).bounding_box()
        assert b["x"] + b["width"] <= 1280 - 20, sel
    assert pg.locator("#clip-name").bounding_box()["height"] < 30      # "Clip 2 · 3.0 s" on one line
    # the picture: at the end of the clip it's zoomed to 140%
    pg.evaluate("seekTo(offsets()[1] + state.plan.pieces[1].end - state.plan.pieces[1].start - 0.02)")
    pg.wait_for_timeout(300)
    scale = pg.evaluate("(() => { const m = players().find((x) => x.classList.contains('active')) || players()[0];"
                        " return parseFloat(m.style.transform.replace('scale(', '')) || 0; })()")
    snap(pg, "5f-right-click-zoom")
    assert abs(scale - 1.4) < 0.02, scale
    # keys typed in the list don't split or delete clips
    pg.locator("#ctx-look").focus()
    pg.keyboard.press("s")          # the list's own "type to choose": next look starting with S
    pg.keyboard.press("Delete")
    pg.wait_for_function("state.plan.pieces[1].look.name === 'pull'")
    assert clips.count() == pg.evaluate("state.plan.pieces.length") and pg.evaluate("state.plan.pieces.length") >= 3
    # a drift, then Undo twice goes back to how it was filmed
    pg.locator("#ctx-look").select_option("drift_l")
    pg.wait_for_function("state.plan.pieces[1].look.name === 'drift_l'")
    expect(pg.locator("#ctx-depth-val")).to_have_text("115%")
    # choose the point the zoom moves toward: from the menu, then a click in the picture
    expect(pg.locator("#ctx-aim-note")).to_have_text("No face found here, so it zooms toward the middle.")
    expect(pg.locator("#ctx-aim-auto")).to_be_hidden()
    pg.locator("#ctx-aim").click()
    expect(menu).to_be_hidden()
    expect(pg.locator("#aim-tip")).to_be_visible()
    snap(pg, "5g-choose-zoom-point")
    expect(pg.locator("#toast-undo")).to_be_hidden()      # an instruction, nothing to undo
    sb = pg.locator("#screenbox").bounding_box()
    pg.mouse.click(sb["x"] + sb["width"] * 0.3, sb["y"] + sb["height"] * 0.6)
    pg.wait_for_function("state.plan.pieces[1].face.how === 'you'")
    f = look()["face"]
    assert abs(f[0] - 0.3) < 0.01 and abs(f[1] - 0.6) < 0.01, f
    assert look()["look"] == "drift_l"                   # the move itself is kept
    assert abs(pg.evaluate("state.plan.pieces[1].look.ay") - 0.6) < 0.01   # a left drift keeps that height
    assert pg.evaluate("state.plan.pieces[2].face.how") != "you"           # other clips untouched
    clips.nth(1).click(button="right")
    expect(pg.locator("#ctx-aim-note")).to_have_text("Zooms toward the spot you chose.")
    expect(pg.locator("#ctx-aim-auto")).to_be_visible()
    pg.locator("#ctx-aim-auto").click()
    pg.wait_for_function("state.plan.pieces[1].face.how !== 'you'")
    pg.keyboard.press("Escape")
    expect(menu).to_be_hidden()
    pg.keyboard.press("Control+z")                       # the aim came back with one Undo...
    pg.wait_for_function("state.plan.pieces[1].face.how === 'you'")
    pg.keyboard.press("Control+z")                       # ...and went with the next
    pg.wait_for_function("state.plan.pieces[1].face.how !== 'you'")
    # closing the menu gives the keyboard back: Ctrl+Z undoes, step by step, to how it was filmed
    for _ in range(4):
        pg.keyboard.press("Control+z")
    pg.wait_for_function("state.plan.pieces[1].look.name === 'none'")

    # with matched zooms on, the menu offers the two framings and the shared close-up depth
    pg.locator("#matched").check()
    clips.nth(2).click(button="right")
    names = pg.evaluate("[...$('ctx-look').options].filter(o => !o.hidden).map(o => o.value)")
    assert sorted(names) == ["match", "none"], names
    expect(pg.locator("#ctx-depth-label")).to_have_text("All close-ups")
    pg.close()
