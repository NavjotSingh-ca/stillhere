"""Small versions of pictures for the window, also of damaged ones.

This only ever reads. It must never decide whether a file is damaged: that is the job
of `formats`, and what is shown here is made to look as good as it can.
"""

import io
import warnings

MOST = 150 << 20  # bigger than any photo; not worth the wait


def small(path, width, height):
    """The picture as the bytes of a PNG that fits, or None if it cannot be shown."""
    try:
        from PIL import Image
    except ImportError:
        return None
    try:
        with open(path, "rb") as file:
            data = file.read(MOST + 1)
    except OSError:
        return None
    if len(data) > MOST:
        return None
    # A JPEG that was cut off shows its good part if it is told that it ends here.
    # (Pillow has a switch for this, but it would also blind a check that is running.)
    for attempt in (data, data + b"\xff\xd9"):
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                with Image.open(io.BytesIO(attempt)) as picture:
                    return _fit(picture, width, height)
        except Exception:  # broken files can upset a decoder in any way
            continue
    return None


def _fit(picture, width, height):
    from PIL import ImageOps

    picture.draft("RGB", (width * 2, height * 2))
    turned = ImageOps.exif_transpose(picture).convert("RGB")
    turned.thumbnail((width, height))
    out = io.BytesIO()
    turned.save(out, "PNG")
    return out.getvalue()
