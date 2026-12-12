"""Fast checks of the retake logic, using made-up word timings (no listening needed)."""
from takecutter.takes import analyse, kept_spans, similarity, split_utterances, tokens


def say(text: str, start: float, word_len: float = 0.3, prob: float = 0.95) -> list[dict]:
    out, t = [], start
    for w in text.split():
        out.append({"word": " " + w, "start": t, "end": t + word_len - 0.05, "prob": prob})
        t += word_len
    return out


def kept_texts(lines):
    return [line.takes[line.chosen].text for line in lines]


def test_retake_keeps_last_complete_take():
    words = (say("Hello and welcome.", 1) + say("The key is sunlight every single day,", 5)
             + say("The key is sunlight every day,", 9))
    lines = analyse(words)
    assert len(lines) == 2
    assert kept_texts(lines) == ["Hello and welcome.", "The key is sunlight every day,"]
    assert not lines[1].unsure


def test_false_start_and_practice_are_dropped():
    words = (say("The most important", 1) + say("The most important thing is light.", 4)
             + say("water them deeply", 8, prob=0.7) + say("Water them deeply twice a week.", 11))
    lines = analyse(words)
    assert [len(l.takes) for l in lines] == [2, 2]
    assert kept_texts(lines) == ["The most important thing is light.", "Water them deeply twice a week."]


def test_one_word_false_start():
    lines = analyse(say("So", 1) + say("So today we plant seeds.", 2.5))
    assert len(lines) == 1 and kept_texts(lines) == ["So today we plant seeds."]


def test_different_lines_stay_separate():
    words = (say("First, dig a small hole.", 1) + say("Then place the seedling inside.", 4)
             + say("Finally, water it well.", 8))
    assert len(analyse(words)) == 3


def test_cut_short_last_take_picks_earlier_and_flags_it():
    words = say("Plant them about two feet apart.", 1) + say("Plant them about", 5)
    lines = analyse(words)
    assert len(lines) == 1
    assert kept_texts(lines) == ["Plant them about two feet apart."]
    assert lines[0].unsure  # the user should check this row


def test_hard_to_hear_is_flagged():
    lines = analyse(say("Mumble mumble something here.", 1, prob=0.3))
    assert lines[0].unsure


def test_two_sentence_passage_said_twice():
    words = (say("Tomatoes love heat.", 1) + say("They hate frost.", 2.5)
             + say("Tomatoes love the heat.", 6) + say("They hate frost.", 7.5))
    lines = analyse(words)
    assert len(lines) == 2
    assert [l.chosen for l in lines] == [1, 1]


def test_script_helps_keep_similar_lines_apart():
    a, b = "Use a large pot for tomatoes.", "Use a large pot for peppers."
    words = say(a, 1) + say(b, 5)
    assert len(analyse(words)) == 1  # without a script these look like a retake
    assert len(analyse(words, script=f"{a}\n{b}")) == 2


def test_similarity_basics():
    assert similarity(tokens("the most important"), tokens("the most important thing is light")) == 1.0
    assert similarity(tokens("dig a hole"), tokens("water the plant")) < 0.3


def test_nearly_same_but_different_words_is_flagged():
    lines = analyse(say("Click the red button.", 1) + say("Click the blue button.", 4))
    assert lines[0].unsure


def test_pause_inside_a_sentence_is_kept_whole():
    # "When you water them," (0.9 s pause) "always water the soil." then a long pause, a new sentence
    utts = split_utterances(say("When you water them,", 1) + say("always water the soil.", 3.05)
                            + say("Next, the pruning.", 8))
    assert len(utts) == 3
    spans = kept_spans([(u, i) for i, u in enumerate(utts)], utts)
    assert [ids for _, _, ids in spans] == [[0, 1], [2]]


def test_full_stop_or_long_pause_ends_the_sentence():
    utts = split_utterances(say("Plant in spring.", 1) + say("Water often.", 2.9)
                            + say("And then", 6) + say("wait for summer.", 8.5))
    spans = kept_spans([(u, i) for i, u in enumerate(utts)], utts)
    assert [ids for _, _, ids in spans] == [[0], [1], [2], [3]]


def test_dropped_take_in_between_is_not_joined():
    utts = split_utterances(say("Water them deeply", 1) + say("Water them deeply twice a week.", 2.8))
    spans = kept_spans([(utts[1], 0)], utts)
    assert len(spans) == 1 and spans[0][0] == utts[1].start


def test_quick_restart_without_a_pause_is_split():
    words = say("Water them in the eve", 1) + say("water them in the morning, not the evening.", 2.55)  # 0.05 s apart
    lines = analyse(words)
    assert len(lines) == 1 and len(lines[0].takes) == 2
    assert kept_texts(lines) == ["water them in the morning, not the evening."]
    assert not lines[0].unsure  # an obvious stumble needn't be checked


def test_phrase_said_twice_on_purpose_is_not_split():
    lines = analyse(say("Growing tomatoes is fun because growing tomatoes gives you fresh food.", 1))
    assert len(lines) == 1 and len(lines[0].takes) == 1


def test_stutter_is_removed_but_flagged():
    lines = analyse(say("So so that's all for today.", 1))
    assert kept_texts(lines) == ["so that's all for today."]
    assert lines[0].unsure
