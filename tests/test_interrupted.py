"""Pull the plug at every step of a repair and of saving the record."""

import os
import shutil

import pytest

from stillhere.core import check, load, repair

NAMES = ["a.txt", "one/b.txt", "one/two/c.bin"]


class Unplugged(BaseException):
    """Not an Exception, so that nothing in the program can catch it."""


def unplug_at(monkeypatch, step):
    """Stop everything just before the step-th change to the disk."""
    count = [0]

    def wrap(real):
        def stop_or_run(*args, **kwargs):
            count[0] += 1
            if count[0] == step:
                raise Unplugged
            return real(*args, **kwargs)

        return stop_or_run

    for module, name in [(os, "replace"), (shutil, "copyfile"), (os, "utime"), (os, "fsync")]:
        monkeypatch.setattr(module, name, wrap(getattr(module, name)))


def contents(folder):
    return {p.read_bytes() for p in folder.rglob("*") if p.is_file()}


@pytest.fixture
def harmed(tmp_path):
    folder, backup = tmp_path / "folder", tmp_path / "backup"
    for name in NAMES:
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(name * 3)
    check(folder)
    shutil.copytree(folder, backup)
    (folder / "a.txt").write_text("")
    (folder / "one" / "b.txt").unlink()
    shutil.rmtree(folder / "one" / "two")
    (folder / "one" / "two").write_text("in the way")
    return folder, backup


@pytest.mark.parametrize("step", range(1, 16))
def test_repair_can_be_run_again_after_being_cut_off(harmed, monkeypatch, step):
    folder, backup = harmed
    record, before = load(folder), contents(folder)
    with monkeypatch.context() as patch:
        unplug_at(patch, step)
        try:
            repair(folder, backup)
        except Unplugged:
            pass
    assert load(folder) == record
    assert before <= contents(folder)

    assert repair(folder, backup)[1] == []
    for name in NAMES:
        assert (folder / name).read_text() == name * 3
    assert before <= contents(folder)


@pytest.mark.parametrize("step", range(1, 5))
def test_record_survives_being_cut_off(tmp_path, monkeypatch, step):
    (tmp_path / "a.txt").write_text("a")
    check(tmp_path)
    old = load(tmp_path)
    (tmp_path / "b.txt").write_text("b")
    with monkeypatch.context() as patch:
        unplug_at(patch, step)
        try:
            check(tmp_path)
        except Unplugged:
            pass
    assert old.items() <= load(tmp_path).items()
