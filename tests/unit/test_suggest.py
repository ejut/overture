from overture.library.suggest import text_score, typos, word_score


def test_typos_counts_edits_and_swaps_within_a_limit() -> None:
    assert typos("beatles", "beatles", 2) == 0
    assert typos("beatels", "beatles", 2) == 1  # neighbours swapped
    assert typos("radiohed", "radiohead", 2) == 1
    assert typos("abc", "xyz", 2) is None
    assert typos("a", "abcdef", 2) is None


def test_word_scores_rank_exact_over_prefix_over_inside_over_typo() -> None:
    scores = [
        word_score("moon", "moon"),
        word_score("moo", "moon"),
        word_score("mooon", "moon"),
        word_score("oon", "moon"),
    ]
    assert scores == sorted(scores, reverse=True) and all(s > 0 for s in scores)
    assert word_score("xyz", "moon") == 0.0
    assert word_score("ab", "ax") == 0.0  # very short words get no typo tolerance


def test_every_typed_word_must_match_something() -> None:
    words = ["the", "dark", "side", "of", "the", "moon"]
    assert text_score(["dark", "moon"], words) > 0.9
    assert text_score(["drak", "mon"], words) > 0.5  # typos
    assert text_score(["dark", "pizza"], words) == 0.0
    assert text_score(["radiohed"], ["radiohead"]) > 0.7  # an unfinished and mistyped word
