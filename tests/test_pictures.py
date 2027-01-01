import io

import pytest

Image = pytest.importorskip("PIL.Image")

from stillhere.formats import problem  # noqa: E402
from stillhere.pictures import small  # noqa: E402


def photo(path, size=(800, 600), **more):
    Image.effect_noise(size, 60).convert("RGB").save(path, **more)
    return path


def opened(data):
    return Image.open(io.BytesIO(data))


def test_a_photo_is_made_to_fit(tmp_path):
    picture = opened(small(photo(tmp_path / "a.jpg"), 200, 150))
    assert picture.format == "PNG" and picture.size == (200, 150)


def test_a_photo_lying_on_its_side_is_turned(tmp_path):
    exif = Image.Exif()
    exif[0x0112] = 6
    picture = opened(small(photo(tmp_path / "a.jpg", exif=exif), 200, 200))
    assert picture.height > picture.width


def test_a_cut_off_photo_still_shows_its_good_part(tmp_path):
    path = photo(tmp_path / "a.jpg")
    path.write_bytes(path.read_bytes()[: path.stat().st_size // 2])
    picture = opened(small(path, 200, 150)).convert("L")
    top = picture.crop((0, 0, 200, 40)).getextrema()
    bottom = picture.crop((0, 130, 200, 150)).getextrema()
    assert top[1] - top[0] > 20 > bottom[1] - bottom[0]
    # Showing it must not teach the checker to accept it.
    assert problem(path)


@pytest.mark.parametrize("content", [b"", b"junk", b"\x89PNG\r\n\x1a\n" + b"x" * 90])
def test_what_is_not_a_picture_is_not_shown(tmp_path, content):
    path = tmp_path / "a.png"
    path.write_bytes(content)
    assert small(path, 200, 150) is None
    assert small(tmp_path / "nothing", 200, 150) is None
