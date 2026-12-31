import re

import pytest

from stillhere import story
from stillhere.core import Report
from stillhere.story import BAD, CALM, GOOD, WARN, Row

KNOWN = {"a.jpg": 1, "b.mp4": 1, "c.txt": 1}


def test_damage_comes_first_and_warns_about_the_backup():
    report = Report(damaged={"a.jpg": "ends too early"}, changed=["x.jpg"], unchanged=5)
    said = story.checked(report, KNOWN)
    assert (said.tone, said.headline) == (BAD, "1 photo is damaged")
    assert "do not copy this folder over your backup" in said.text
    assert said.main == ("Bring it back", "repair")
    assert [(r.name, r.kind) for r in said.rows] == [("a.jpg", "damaged"), ("x.jpg", "changed")]


@pytest.mark.parametrize("report, headline", [
    (Report(missing=["a.jpg", "b.mp4"]), "2 files are missing"),
    (Report(damaged={"a.jpg": "x"}, missing=["b.mp4"]), "2 files are damaged or missing"),
    (Report(unreadable={"b.mp4": "I/O error"}), "1 video is damaged"),
    (Report(changed=["a.jpg"]), "1 photo has changed"),
    (Report(changed=["a.jpg", "z.png"]), "2 photos have changed"),
    (Report(damaged={"new.jpg": "ends too early"}), "1 photo does not open properly"),
    (Report(unchanged=1), "Your file is fine"),
    (Report(unchanged=1200, new=["n"]), "All 1,201 files are fine"),
    (Report(), "This folder is empty"),
])
def test_headlines(report, headline):
    assert story.checked(report, KNOWN).headline == headline


def test_a_file_that_was_always_broken_cannot_be_repaired_but_can_be_kept():
    row = story.checked(Report(damaged={"new.jpg": "ends too early"}), KNOWN).rows[0]
    assert (row.kind, row.can) == ("broken", ("keep",))


def test_all_is_well_only_if_the_list_could_be_saved():
    assert story.checked(Report(unchanged=3), {}).tone == GOOD
    assert story.checked(Report(unchanged=3, unsaved="read-only"), {}).tone == WARN


def test_what_can_help_depends_on_what_there_is():
    report = Report(damaged={"a.jpg": "x"})
    assert "Connect your backup" in story.checked(report, KNOWN).text
    assert "Your backup may" in story.checked(report, KNOWN, backup=True).text
    assert "repair data" in story.checked(report, KNOWN, protected=True).text


def test_repair_is_only_called_done_when_nothing_is_left():
    rows = [Row("a.jpg", "damaged", "x", ("repair",)), Row("b.jpg", "changed", "y", ("old",))]
    assert story.repaired(["a.jpg", "b.jpg"], [], rows).tone == GOOD
    part = story.repaired(["a.jpg"], [], rows)
    assert (part.tone, part.rows) == (WARN, rows[1:])
    failed = story.repaired(["a.jpg"], ["b.jpg"], rows, backup=True)
    assert failed.tone == BAD and failed.main[1] == "backup"
    assert failed.headline == "1 photo is back, but 1 photo could not be brought back"
    assert story.repaired([], ["b.jpg"], rows).headline == "1 photo could not be brought back"


def test_a_backup_is_complete_only_if_everything_was_compared():
    assert story.compared(5, [], [], []).tone == GOOD
    for found in (["a"], [], []), ([], ["a"], []), ([], [], ["a"]):
        said = story.compared(5, *found)
        assert said.tone == WARN and len(said.rows) == 1 and not said.rows[0].can


def test_giving_up_on_a_file_is_asked_about_and_a_change_is_not():
    assert story.sure([Row("a", "changed", "")]) is None
    assert "Forget 1 file?" in story.sure([Row("a", "missing", "")])[0]
    assert "cannot be repaired" in story.sure([Row("a", "damaged", ""), Row("b", "missing", "")])[1]


def test_after_keeping_some_the_rest_is_still_shown():
    rows = [Row("a.jpg", "damaged", "x", ("repair", "keep")), Row("b.jpg", "changed", "y")]
    assert story.accepted(rows, ["b.jpg"]).tone == BAD
    assert story.accepted(rows, ["a.jpg"]).tone == WARN
    assert story.accepted(rows, ["a.jpg", "b.jpg"]).tone == GOOD


def test_time_and_paths_in_words():
    assert story.ago(100, 130) == "just now"
    assert story.ago(0, 3700) == "1 hour ago"
    assert story.ago(0, 9 * 86400) == "9 days ago"
    assert story.ago(500, 0) == "just now"  # a clock that was set back
    assert len(story.short("/x" * 90, 46)) == 46 and story.short("/x") == "/x"
    assert "Last checked 9 days ago" in story.ready("f", 4, 1, 1 + 9 * 86400).text


def every():
    rows = [Row("a.jpg", "damaged", "x", ("repair",))]
    yield from (story.welcome(), story.ready("f", 0), story.ready("f", 3), story.stopped())
    yield from (story.working(w, 3, 9) for w in story.WORDS)
    yield from (story.repaired(["a"], [], []), story.repaired([], ["a"], rows))
    yield from (story.compared(1, [], [], []), story.compared(1, ["a"], [], []))
    yield from (story.protected(1, 0, []), story.protected(1, 0, ["a"]))
    yield from (story.record_damaged(), story.trouble("x"), story.away("f"))
    yield from (story.wrong_backup("x"), story.checked(Report(new=["a"]), {}, first=True))


def test_every_story_offers_a_next_step_and_never_speaks_of_commands():
    for said in every():
        assert said.headline and said.main, said
        assert not re.search(r"stillhere (check|repair|accept|verify|restore)", said.text), said
        assert "None" not in said.text + said.headline
    assert story.welcome().tone == CALM
