"""Your own timeline edits (trimmed edges, splits, cut-out parts) and dead-air splitting."""
import numpy as np

from takecutter import cuts

FPS = 30


def test_trim_split_and_cut_out():
    base = [{"start": 1.0, "end": 5.0, "lines": [0]}, {"start": 6.0, "end": 9.0, "lines": [1]}]
    # nothing changed: same clips, both "whole"
    out = cuts.apply_edits(base, [], [], FPS)
    assert [(p["start"], p["end"], p["whole"]) for p in out] == [(1.0, 5.0, True), (6.0, 9.0, True)]
    # trim the start of the first clip and the end of the second
    out = cuts.apply_edits(base, [[1.0, 1.8], [8.5, 9.0]], [], FPS)
    assert [(p["start"], p["end"]) for p in out] == [(1.8, 5.0), (6.0, 8.5)]
    assert not out[0]["whole"]
    # split the first clip at 3 s, then cut out the first part
    out = cuts.apply_edits(base, [], [3.0], FPS)
    assert [(p["start"], p["end"]) for p in out[:2]] == [(1.0, 3.0), (3.0, 5.0)]
    assert [p["key"] for p in out] == ["0:0", "0:1", "1:0"]
    out = cuts.apply_edits(base, [[1.0, 3.0]], [3.0], FPS)
    assert [(p["start"], p["end"]) for p in out] == [(3.0, 5.0), (6.0, 9.0)]
    # times land on picture frames
    out = cuts.apply_edits(base, [[1.0, 1.517]], [], FPS)
    assert abs(out[0]["start"] * FPS - round(out[0]["start"] * FPS)) < 0.01
    # a cut-out that leaves only a sliver drops the clip
    out = cuts.apply_edits(base, [[1.0, 4.95]], [], FPS)
    assert [(p["start"], p["end"]) for p in out] == [(6.0, 9.0)]


def test_dead_air_inside_a_sentence_is_split_but_short_pauses_are_not():
    db = np.full(1000, -60.0)          # 10 s of silence...
    db[100:200] = -20                  # voice 1-2 s
    db[230:300] = -20                  # 0.3 s pause, voice 2.3-3 s
    db[600:700] = -20                  # 3 s of dead air, voice 6-7 s
    th = -40
    parts = cuts.split_dead_air([(1.0, 7.0, [0])], db, th)
    assert [(round(a, 2), round(b, 2)) for a, b, _ in parts] == [(1.0, 3.0), (6.0, 7.0)]


def test_halves_of_a_split_line_are_not_whole():
    base = [{"start": 1.0, "end": 3.0, "lines": [0]}, {"start": 6.0, "end": 7.0, "lines": [0]}]
    out = cuts.apply_edits(base, [], [], FPS)
    assert not any(p["whole"] for p in out)


def test_word_stamped_in_silence_moves_to_the_voice():
    db = np.full(1000, -60.0)
    db[100:200] = -10   # "intercepted" ends at 2 s
    db[600:700] = -10   # "This whole possession" starts at 6 s
    words = [{"word": " intercepted.", "start": 1.5, "end": 2.0},
             {"word": " This", "start": 2.0, "end": 2.6},        # wrongly in the silence
             {"word": " whole", "start": 6.25, "end": 6.6}]
    out = cuts.fix_stray_words(words, db, -40)
    assert out[1]["start"] == 6.0 and out[1]["end"] <= 6.25
    assert out[0] == words[0] and out[2] == words[2]


def test_soft_sentence_ending_is_not_moved():
    db = np.full(1000, -60.0)
    db[100:150] = -10
    db[600:700] = -10
    words = [{"word": " it", "start": 1.0, "end": 1.4}, {"word": " out.", "start": 1.45, "end": 2.2},
             {"word": " Next", "start": 6.0, "end": 6.3}]
    assert cuts.fix_stray_words(words, db, -40) == words
