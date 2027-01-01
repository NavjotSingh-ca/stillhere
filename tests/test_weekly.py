import os
import plistlib
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest

from stillhere import weekly
from stillhere.backup import backup
from stillhere.cli import main
from stillhere.core import RECORD, check, protect

DAY = 86400


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A home folder of its own, and a computer that is asked for nothing."""
    monkeypatch.setattr(weekly.Path, "home", lambda: tmp_path / "home")
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    (tmp_path / "home").mkdir()
    asked = []
    monkeypatch.setattr(weekly, "_run", lambda *words, check=True: asked.append(words) or True)
    monkeypatch.setattr(os, "nice", lambda n: 0, raising=False)
    return asked


@pytest.fixture
def folder(tmp_path, home):
    path = tmp_path / "files"
    path.mkdir()
    (path / "a.txt").write_text("hello " * 50)
    check(path)
    weekly.remember(weekly=[str(path)])
    weekly.note_check(path, now=1000)
    return path


def ruin(folder):
    path = folder / "a.txt"
    stat = path.stat()
    path.write_text("jello " * 50)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))


def look(day):
    shown = []
    done = weekly.run(lambda *found: shown.append(found), now=1000 + day * DAY)
    return next(iter(done.values()), None), shown


def test_it_waits_a_week_and_says_nothing_if_all_is_well(folder):
    assert look(3) == ("not yet", [])
    assert look(7) == ("fine", [])
    assert look(8) == ("not yet", [])
    assert look(14) == ("fine", [])


def test_it_speaks_up_every_week_until_it_is_dealt_with(folder):
    ruin(folder)
    what, shown = look(7)
    assert what == "trouble"
    assert shown[0][0] == str(folder) and list(shown[0][1].damaged) == ["a.txt"]
    assert look(8) == ("not yet", [])
    assert look(14)[0] == "trouble"


def test_two_folders_in_trouble_are_shown_one_a_day(folder, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    (other / "a.txt").write_text("hello " * 50)
    check(other)
    weekly.remember(weekly=[str(folder), str(other)])
    ruin(folder)
    ruin(other)
    assert [found[0] for found in look(7)[1]] == [str(folder)]
    assert [found[0] for found in look(8)[1]] == [str(other)]
    assert look(9)[1] == []


def test_if_nobody_could_be_told_it_tries_again_the_next_day(folder):
    ruin(folder)

    def no_screen(*found):
        raise RuntimeError("no screen")

    with pytest.raises(RuntimeError):
        weekly.run(no_screen, now=1000 + 7 * DAY)
    assert look(8)[0] == "trouble"


def test_a_disk_that_is_away_is_mentioned_once_a_month(folder, tmp_path):
    folder.rename(tmp_path / "away")
    assert look(7) == ("not connected", [])
    assert look(40) == ("away", [(str(folder), None)])
    assert look(41) == ("not connected", [])
    assert look(75)[0] == "away"


def test_an_empty_place_where_the_disk_should_be_is_not_a_loss(folder, tmp_path):
    folder.rename(tmp_path / "away")
    folder.mkdir()
    assert look(7) == ("not connected", [])
    assert list(folder.iterdir()) == []


def test_a_damaged_list_is_shown(folder):
    (folder / RECORD).write_text("junk")
    assert look(7) == ("trouble", [(str(folder), None)])


def test_it_keeps_the_repair_data_up_to_date(folder):
    protect(folder)
    (folder / "b.txt").write_text("new " * 80)
    before = len(list((folder / ".stillhere-recovery").glob("*.rs")))
    assert look(7)[0] == "fine"
    assert len(list((folder / ".stillhere-recovery").glob("*.rs"))) == before + 1


def with_backup(folder, tmp_path):
    copy = tmp_path / "usb" / "files"
    backup(folder, copy)
    weekly.set_backup(folder, copy)
    weekly.note_backup(folder, now=1000)
    (folder / "new.txt").write_text("new")
    return copy


def test_the_backup_is_brought_up_to_date_too(folder, tmp_path):
    copy = with_backup(folder, tmp_path)
    assert look(7) == ("fine", [])
    assert (copy / "new.txt").read_text() == "new"
    assert weekly.last_backup(folder) == 1000 + 7 * DAY


def test_a_backup_that_was_only_chosen_is_not_written_to(folder, tmp_path):
    (tmp_path / "usb").mkdir()
    weekly.set_backup(folder, tmp_path / "usb")
    assert look(7) == ("fine", [])
    assert list((tmp_path / "usb").iterdir()) == []


def test_damage_does_not_reach_the_backup(folder, tmp_path):
    copy = with_backup(folder, tmp_path)
    ruin(folder)
    assert look(7)[0] == "trouble"
    assert (copy / "a.txt").read_text().startswith("hello") and (copy / "new.txt").exists()


def test_once_a_month_every_byte_of_the_backup_is_read(folder, tmp_path):
    copy = with_backup(folder, tmp_path)
    ruin(copy)
    look(7)
    assert (copy / "a.txt").read_text().startswith("jello")
    look(35)
    assert (copy / "a.txt").read_text().startswith("hello")


def test_an_unplugged_backup_is_mentioned_after_two_months(folder, tmp_path):
    copy = with_backup(folder, tmp_path)
    copy.parent.rename(tmp_path / "drawer")
    for day in range(7, 60, 7):
        assert look(day) == ("fine", [])
    assert look(63) == ("away", [(str(folder), None)])
    assert look(70) == ("fine", [])
    assert not copy.exists()


def test_a_full_backup_disk_is_mentioned(folder, tmp_path, monkeypatch):
    with_backup(folder, tmp_path)
    monkeypatch.setattr("stillhere.backup.SPARE", 1 << 70)
    what, shown = look(7)
    assert what == "trouble" and "not enough room" in str(shown[0][1])
    assert weekly.last_backup(folder) == 1000


def test_the_backup_chosen_in_an_earlier_version_is_known(home):
    weekly.remember(folder="/a", backup="/b")
    assert weekly.backup_of("/a") == "/b" and weekly.backup_of("/c") == ""
    weekly.set_backup("/c", "/d")
    assert (weekly.backup_of("/a"), weekly.backup_of("/c")) == ("/b", "/d")


def test_two_checks_do_not_run_at_once(folder):
    with weekly.one_at_a_time() as mine:
        assert mine
        code = "import sys; from stillhere import weekly\n" \
               "from pathlib import Path\n" \
               "with weekly.one_at_a_time(Path(sys.argv[1])) as mine: print(mine)"
        said = subprocess.run([sys.executable, "-c", code, str(weekly.memory_file())],
                              capture_output=True, text=True, check=True).stdout
        assert said.strip() == "False"
    with weekly.one_at_a_time() as mine:
        assert mine


def test_a_clock_that_was_wrong_does_not_stop_it_for_years(folder):
    weekly.note_check(folder, now=10**11)
    assert look(7)[0] == "fine"


@pytest.mark.parametrize("junk", ["", "[]", "null", '{"weekly": 3}', '{"checked": [1]}', "{"])
def test_unreadable_settings_are_no_reason_to_fail(home, junk):
    weekly.memory_file().write_text(junk)
    assert weekly.folders() == [] and weekly.last_check("x") is None
    assert weekly.run(None) == {}


def test_switching_on_and_off(home, tmp_path):
    first, second = tmp_path / "1", tmp_path / "2"
    weekly.add(first)
    weekly.add(second)
    weekly.add(first)
    assert sorted(weekly.folders()) == [str(first), str(second)]
    asked = len(home)
    weekly.drop(first)
    assert weekly.folders() == [str(second)] and len(home) == asked  # still needed
    weekly.drop(second)
    assert weekly.folders() == [] and len(home) > asked


def test_a_program_that_moved_is_registered_again(home, tmp_path, monkeypatch):
    weekly.add(tmp_path)
    monkeypatch.setattr(weekly, "is_on", lambda: True)
    asked = len(home)
    weekly.follow()
    assert len(home) == asked
    monkeypatch.setattr(sys, "executable", str(tmp_path / "elsewhere"))
    weekly.follow()
    assert len(home) > asked and weekly.recall()["program"][0] == str(tmp_path / "elsewhere")


def test_a_mac_program_in_a_temporary_place_is_not_registered(home, tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", "/private/var/AppTranslocation/X/d/stillhere")
    with pytest.raises(weekly.CannotSchedule, match="Applications"):
        weekly.add(tmp_path)
    assert weekly.folders() == []


ODD = [r'C:\Jo & "Co"\still<here>.exe', "weekly", "run"]


def test_what_windows_is_given():
    task = ET.fromstring(weekly.windows_task(ODD).split("\n", 1)[1])
    space = "{http://schemas.microsoft.com/windows/2004/02/mit/task}"
    assert task.find(f".//{space}Command").text == ODD[0]
    assert task.find(f".//{space}Arguments").text == "weekly run"
    assert task.find(f".//{space}StartWhenAvailable").text == "true"


def test_what_macos_is_given():
    agent = plistlib.loads(weekly.mac_agent(ODD).encode())
    assert agent["ProgramArguments"] == ODD
    assert agent["StartCalendarInterval"] == {"Hour": 12, "Minute": 0}


@pytest.mark.skipif(sys.platform == "win32", reason="paths of Linux")
def test_linux_with_and_without_systemd(home, monkeypatch):
    monkeypatch.setattr(weekly.shutil, "which", lambda name: name)
    weekly._linux(["/opt/100% $me/python", "weekly", "run"])
    service, timer = weekly._units()
    assert 'ExecStart="/opt/100%% $$me/python" "weekly" "run"' in service.read_text()
    assert "Persistent=true" in timer.read_text() and not weekly._login().exists()

    monkeypatch.setattr(weekly.shutil, "which", lambda name: None)
    weekly._linux(["/opt/py", "weekly", "run"])
    assert 'Exec="/opt/py" "weekly" "run"' in weekly._login().read_text()


def test_the_commands(folder, monkeypatch, capsys):
    monkeypatch.setattr(weekly, "is_on", lambda: True)
    monkeypatch.setattr(weekly, "turn_on", lambda: ["x"])
    assert main(["weekly", "on", str(folder)]) == 0
    assert "is checked once a week" in capsys.readouterr().out
    assert main(["weekly", "on"]) == 2
    assert main(["weekly", "on", str(folder / "no")]) == 2
    assert main(["weekly"]) == 0
    assert main(["weekly", "off", str(folder)]) == 0
    assert "No folder" in capsys.readouterr().out


def test_this_computer_accepts_it(tmp_path, monkeypatch):
    """Really registers it, so only where that harms nobody."""
    if not os.environ.get("STILLHERE_TEST_SCHEDULE"):
        pytest.skip("only on a computer that is thrown away")
    weekly.add(tmp_path)
    try:
        assert weekly.is_on()
    finally:
        weekly.drop()
    assert not weekly.is_on()


def test_the_backup_command(folder, tmp_path, capsys):
    usb = tmp_path / "usb"
    assert main(["backup", str(folder), str(usb)]) == 2  # not there: never made on thin air
    usb.mkdir()
    assert main(["backup", str(folder), str(usb)]) == 0
    said = capsys.readouterr().out
    assert "1 files are safe in" in said and (usb / "files" / "a.txt").exists()
    ruin(folder)
    assert main(["backup", str(folder), str(usb), "--thorough"]) == 1
    assert "LEFT OUT" in capsys.readouterr().out
