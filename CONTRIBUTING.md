# Contributing

The most useful help is a report from a real folder of files: something called
damaged that is fine, or something broken that was not noticed. Please do not
attach private photos. The file type, the camera or program that made it, and the
message are usually enough.

To work on the code, with [uv](https://docs.astral.sh/uv/):

```sh
uv run pytest -q
uv run ruff check .
```

The layout of the repair data is described at the top of
`src/stillhere/recovery.py`.

Two rules:

1. Never delete or overwrite someone's file without keeping it.
2. Say it in words a person who does not program would understand.
