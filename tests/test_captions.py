"""Captions: grouping words, timing, the .srt file and the .ass layout."""
from takecutter import captions


def words(text, start=0.0, step=0.3, piece=0):
    out = []
    for k, t in enumerate(text.split()):
        out.append({"text": t, "start": round(start + k * step, 3), "end": round(start + k * step + 0.25, 3), "piece": piece})
    return out


def test_groups_of_three_are_balanced_and_end_at_sentences():
    ev = captions.chunk(words("one two three four. five six seven eight nine ten eleven"), 3)
    assert [e["text"] for e in ev] == ["one two", "three four.", "five six", "seven eight nine", "ten eleven"]


def test_whole_sentences_split_evenly_preferring_a_comma():
    ev = captions.chunk(words("Panathinaikos finally beats Olympiacos with a dominant second half, so let's get into it."), 0)
    assert [e["text"] for e in ev] == ["Panathinaikos finally beats Olympiacos with a dominant second half,",
                                      "so let's get into it."]
    ev = captions.chunk(words("we went out early, and then we came back home again tonight"), 0)
    assert ev[0]["text"].endswith("early,")


def test_a_pause_or_a_cut_starts_a_new_caption():
    ws = words("hello there") + words("after the cut", start=0.7, piece=1)
    assert [e["text"] for e in captions.chunk(ws, 3)] == ["hello there", "after the cut"]
    ws = words("hello there") + words("after a pause", start=2.0)
    assert len(captions.chunk(ws, 0)) == 2


def test_caption_stays_until_the_next_one():
    ev = captions.chunk(words("a b c d e f"), 3)
    assert ev[0]["end"] == ev[1]["start"]
    assert ev[-1]["end"] == ev[-1]["words"][-1]["end"] + captions.HOLD


def test_srt_times_and_numbers():
    text = captions.srt(words("Hello world. This is a test.", start=61.5))
    assert text.startswith("1\n00:01:01,500 --> ")
    assert "2\n00:01:02,100 --> " in text and "This is a test." in text


def test_ass_highlights_the_word_being_said():
    opt = captions.options({"style": "pop"})
    ev = captions.chunk(words("one two three"), 3)
    out = captions.ass(ev, opt, 1080, 1920)
    dialogue = [l for l in out.splitlines() if l.startswith("Dialogue")]
    assert len(dialogue) == 3                     # one per word
    assert "{\\1c&H0034E2FF}TWO" in dialogue[1]   # yellow on the second word, big capitals
    assert "Poppins ExtraBold" in out and "PlayResY: 1920" in out


def test_hdr_captions_use_paper_white():
    opt = captions.options({"style": "minimal"})
    out = captions.ass(captions.chunk(words("hi"), 0), opt, 1080, 1920, "arib-std-b67")
    assert "&H00BFBFBF" in out    # 75% white for HLG


def test_fixing_a_line_keeps_word_times_when_it_can():
    ws = [{"word": " Panethonakos", "start": 1.0, "end": 1.6}, {"word": " wins", "start": 1.7, "end": 2.0}]
    fixed = captions.fix_words(ws, "Panathinaikos wins")
    assert [w["start"] for w in fixed] == [1.0, 1.7] and fixed[0]["word"].strip() == "Panathinaikos"
    spread = captions.fix_words(ws, "Panathinaikos wins again")
    assert len(spread) == 3 and spread[0]["start"] == 1.0 and abs(spread[-1]["end"] - 2.0) < 1e-9


def test_every_font_has_metrics():
    m = captions.font_metrics()
    assert set(m) == set(captions.FONTS)
    assert all(0.5 < v["em"] < 1.2 for v in m.values())
