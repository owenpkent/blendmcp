## What

<!-- What does this PR do, and why? Link the issue if there is one. -->

## Checklist

- [ ] `uv run ruff check .` passes
- [ ] `uv run pytest -q` passes
- [ ] New or changed tools have tests in `tests/` and an entry in `docs/tools.md`
- [ ] Version bumps (if any) are made in both places (`pyproject.toml` and `bl_info`) and `uv.lock` is re-locked (see `docs/releasing.md`)
- [ ] `CHANGELOG.md` has an entry under `[Unreleased]`
- [ ] No em dashes in docs or comments (house style)

## Smoke test

<!-- If this touches `src/blendmcp/addon.py` or anything that runs inside Blender: which Blender version(s) did you test against, and what did you run? "Tested add_primitive and set_material on Blender 4.5.9 LTS, Windows 11" is enough. The unit tests use a fake `bpy`, so they cannot catch Blender API problems. If it does not touch in-Blender behavior, say "n/a". -->
