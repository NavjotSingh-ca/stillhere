# stillhere

Finds damaged files in a family folder while a good copy still exists.

- Test: `uv run pytest -q` and `uv run ruff check .`
- Numbers in the README come from `uv run python experiments/measure.py`.
- Never delete or overwrite a user's file without keeping it. Never add network access.
- The package has no required dependencies. Pillow is optional.
- Messages are for people who are not programmers: short, plain words.
