# Changes

## 0.2.0

- "Accept everything" no longer accepts damaged files that could still be
  repaired. It takes a second, deliberate step (`--damaged-too`).
- Checking twice no longer overwrites the earlier record kept as `.old`.
- One entry the disk cannot read no longer stops a check or a repair.
- The window is sharp on high-resolution Windows screens.

## 0.1.1

- Old OS/2 bitmaps and big-endian BigTIFF files are no longer called damaged.
- Unreadable files are described in plain words.
- The picture decoder's own error messages no longer appear on screen.

## 0.1.0

First release.
