"""The hub's pages render over the fixture data and over an empty folder, with no browser."""

import pytest
from hubdata import DAY_MS, FIRST_ID, write_history
from streamlit.testing.v1 import AppTest

from zeroaid.hub import app, history
from zeroaid.hub.views import _common


def page_script(name: str) -> None:
    """The script AppTest runs: one page over the matches the environment points at."""
    import streamlit as st

    from zeroaid.hub.views import _common

    st.navigation([_common.page(name)]).run()


def run_page(name: str) -> AppTest:
    return AppTest.from_function(page_script, args=(name,), default_timeout=60).run()


@pytest.fixture(autouse=True)
def fresh_cache():
    _common.loaded.clear()
    yield
    _common.loaded.clear()


@pytest.fixture
def reviews(tmp_path, monkeypatch):
    monkeypatch.setenv("ZEROAID_CONFIG", str(tmp_path / "config.toml"))
    write_history(tmp_path / "reviews", matches=4)
    return tmp_path / "reviews"


@pytest.fixture
def empty(tmp_path, monkeypatch):
    monkeypatch.setenv("ZEROAID_CONFIG", str(tmp_path / "config.toml"))
    (tmp_path / "reviews").mkdir()
    return tmp_path / "reviews"


def texts(at: AppTest) -> str:
    """Everything the page printed as text, to look a phrase up in."""
    kinds = (at.title, at.header, at.subheader, at.markdown, at.text, at.caption)
    parts = [el.value for kind in kinds for el in kind]
    parts += [f"{m.label} {m.value}" for m in at.metric]
    return "\n".join(parts)


def test_the_app_boots_on_the_dashboard(reviews):
    at = AppTest.from_file(app.__file__, default_timeout=60).run()
    assert not at.exception
    assert [m.value for m in at.sidebar.metric] == ["4"]
    assert "Dashboard" in texts(at)


def test_the_app_without_matches_says_so(empty):
    at = AppTest.from_file(app.__file__, default_timeout=60).run()
    assert not at.exception
    assert [i.value for i in at.info] == [_common.EMPTY]


@pytest.mark.parametrize("name", list(_common.PAGES))
def test_every_page_says_so_without_matches(name, empty):
    at = run_page(name)
    assert not at.exception
    assert [i.value for i in at.info] == [_common.EMPTY]


def test_dashboard_shows_the_totals_and_says_what_its_tips_count(reviews):
    at = run_page("dashboard")
    assert not at.exception
    assert ("Matches", "4") in [(m.label, m.value) for m in at.metric]
    assert "Advisor usage" in texts(at)
    tips = next(m for m in at.metric if m.label == "Tips / questions")
    assert "recorded matches" in tips.help
    assert "5:00 in 4 of 4, 10:00 in 4 of 4, the town phase in 4 of 4" in texts(at)


def test_insights_show_cards_with_a_kind_icon(reviews):
    at = run_page("insights")
    assert not at.exception
    cards = [s.value for s in at.subheader]
    assert cards and all(
        c.endswith(("-badge[Act]", "-badge[Watch]", "-badge[Good]")) for c in cards
    )


def test_insights_wait_for_three_matches(tmp_path, empty):
    write_history(empty, matches=2)
    at = run_page("insights")
    assert not at.exception
    assert "need 3 matches; 2 recorded" in at.info[0].value


def test_matches_lists_the_matches_and_filters_them(reviews):
    at = run_page("matches")
    assert not at.exception
    assert at.caption[0].value == "4 of 4 matches"
    at.multiselect[0].select("Macedonians").run()
    assert at.caption[0].value == "2 of 4 matches"
    at.multiselect[0].unselect("Macedonians").run()
    at.text_input[0].input("nonsense").run()
    assert at.caption[0].value == "0 of 4 matches"


def test_matches_search_reads_the_review_text(reviews):
    at = run_page("matches")
    at.text_input[0].input(str(FIRST_ID + 3 * DAY_MS)).run()  # only the review text has the id
    assert at.caption[0].value == "1 of 4 matches"


def test_match_shows_the_newest_review_with_its_stats_and_timeline(reviews):
    at = run_page("match")
    assert not at.exception
    assert at.selectbox[0].value == FIRST_ID + 3 * DAY_MS
    assert "Review" in texts(at) and "Commands" in texts(at) and "Plan changes" in texts(at)
    assert "Slow wood." in texts(at) and "# Match" not in texts(at)
    assert at.selectbox[0].options[0].endswith(" · Macedonians · 20:00")


def test_model_written_plans_are_shown_as_text_not_markdown(reviews, monkeypatch):
    evil = "![x](http://evil.example/p.png) [a](http://evil.example)"
    monkeypatch.setattr(history.Match, "plan_steps", property(lambda self: [(evil, 2)]))
    for page in ("match", "advisor"):
        at = run_page(page)
        assert not at.exception
        assert f"1. {evil} (×2)" in [el.value for el in at.text]
        assert not any(
            evil in el.value for el in at.markdown
        )  # st.markdown would have rendered the image and link


def test_match_puts_the_shown_match_in_the_url(reviews):
    at = run_page("match")
    assert not at.exception
    assert at.query_params["match"] == str(at.selectbox[0].value)


def test_match_reads_the_match_from_the_url(reviews):
    at = AppTest.from_function(page_script, args=("match",), default_timeout=60)
    at.query_params["match"] = str(FIRST_ID + DAY_MS)
    at.run()
    assert not at.exception
    assert at.selectbox[0].value == FIRST_ID + DAY_MS
    at = AppTest.from_function(page_script, args=("match",), default_timeout=60)
    at.query_params["match"] = "nonsense"
    at.run()
    assert not at.exception and at.selectbox[0].value == FIRST_ID + 3 * DAY_MS


def test_every_page_has_a_title_and_the_empty_state_links_the_docs(empty):
    for name, title in _common.PAGES.items():
        at = run_page(name)
        assert [t.value for t in at.title] == [title]
    assert "troubleshooting/" in _common.EMPTY


def test_matches_say_so_when_no_match_fits_and_reset_the_filters(reviews):
    at = run_page("matches")
    at.text_input[0].input("nonsense").run()
    assert "No match fits the filters." in [i.value for i in at.info]
    assert not at.dataframe
    at.button[0].click().run()
    assert at.caption[0].value == "4 of 4 matches" and at.text_input[0].value == ""


def test_advisor_lists_the_questions_and_searches_them(reviews):
    at = run_page("advisor")
    assert not at.exception
    assert "Questions and answers" in texts(at)
    assert ("Tip calls with a tip", "53%") in [(m.label, m.value) for m in at.metric]
    at.text_input[0].input("what now").run()
    assert not at.exception


def test_match_timeline_shows_blanks_and_a_marker_never_none(reviews):
    at = run_page("match")
    timeline = at.dataframe[-1].value
    assert "None" not in timeline.to_string()
    assert list(timeline["Text"]).count("(no tip)") == 2
    assert timeline.loc[timeline["Kind"] == "tip", "Question"].eq("").all()
    assert "2. town | by 12:00" in texts(at)


def test_the_advisor_owns_up_to_records_it_cannot_place(reviews):
    at = run_page("advisor")
    captions = [c.value for c in at.caption]
    assert "1 record predates the first recorded match and belongs to none." in captions
    assert "1 of 1 questions" not in captions and "4 of 4 questions" in captions
    at.text_input[0].input("what now").run()
    assert "4 of 4 questions" in [c.value for c in at.caption]
    at.text_input[0].input("nonsense").run()
    assert "0 of 4 questions" in [c.value for c in at.caption]


def test_the_matches_table_counts_stacked_in_percent_and_matches_from_the_oldest(reviews):
    df = _common.frame(_common.loaded()[0])
    assert df["number"].tolist() == [4, 3, 2, 1]
    assert df["stacked"].iloc[-1] == 20.0  # the oldest: 40 queued of 200 commands
    assert df["longest_gather_gap"].iloc[-1] == 1.5  # 90 s, in minutes


def test_a_column_without_a_value_is_blank_not_none(reviews):
    df = _common.frame(_common.loaded()[0])  # no fixture match ever reaches the city phase
    assert df["city_at"].dtype == "Float64" and df["city_at"].isna().all()
    assert "None" not in df[["city_at"]].to_string()
