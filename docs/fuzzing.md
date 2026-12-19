# Fuzzing

blendmcp reads four kinds of input it did not write: replies from the Blender add-on, commands that reach the add-on's socket, replies and downloads from the asset vendors (Poly Haven, Sketchfab, Hyper3D Rodin, Hunyuan3D), and arguments chosen by a model. The fuzz harness in `fuzz/` throws malformed and hostile versions of each at the code that reads them and checks what comes back.

None of it needs Blender or the network. The add-on is imported through a fake `bpy` (`fuzz/fakes.py`, shared with `tests/conftest.py`) and talks to a scripted fake `requests`. While a target runs, the add-on's `open` and `os.makedirs` are replaced by guards that refuse, and record, any path outside a scratch folder, and the scratch folder is inspected afterwards for anything written beside the unpack folder, which also covers writes made through `zipfile` and `tempfile`.

## What is covered

| Target | Input | The oracle: what must hold for every input |
|---|---|---|
| `reply` | The add-on's reply on the socket, arriving in pieces | A complete reply gives its `result`, or an error carrying the add-on's message, however it was cut. A failure is the plain `Exception` the server documents, and leaves no socket behind |
| `command` | A command arriving at the add-on's socket, in pieces | Every response is a JSON object with a `status`. One complete ASCII command gets exactly one answer: a success only for a known command type whose parameters fit the handler, an error otherwise |
| `provider` | A Poly Haven, Sketchfab or Hunyuan3D API reply (including the Sketchfab download reply), any HTTP status | The documented shape, or an `{"error": text}` object that can go back over the socket. A non-200 status is never a success, the Poly Haven search cap and counts hold, and a URL the reply names that is not https is refused and never requested |
| `archive` | A downloaded model archive (Sketchfab, Hunyuan3D), or a Poly Haven model listing | Nothing is written outside the unpack folder, and the importer is handed an existing model file inside it. The answer is a success or an error object, and no request goes to a model URL that is not https |
| `ids` | Model ids and asset ids from a tool call, on their way into URLs | Every request is https to the vendor's host, and an API token is only ever sent to the host it belongs to |
| `bounds` | Corner coordinates and a target size from an imported model | The box encloses every corner, dimensions are not negative, and the scale factor makes the largest side the target size |
| `args` | Colours, bounding boxes and version lists from a tool call or from the add-on | A colour is four numbers in 0..1 or a `ValueError`. A bbox is a list of ints or a `ValueError`. The update hint appears exactly when the add-on is older |
| `versions` | Folder names under the Blender config folder, and a stray `addon.py` | Only dotted ASCII digits are versions, listed oldest first. Install and uninstall touch only the add-on's own files, and `addon.py` only when it carries the marker. `install-addon` never writes to a Blender older than 3.1 |

A target is only as good as its oracle. "It did not crash" is the weakest one available, so each target also checks the result.

The parts of these modules that the harness does not reach are the sockets themselves (listening, accepting, connecting), the Blender-dependent code (scene edits, materials, importers: they run against a mock, so only what the add-on does around them is checked), and most of the tool wrappers in `server.py`, which are thin and catch every exception. Those are covered by the unit tests.

Not covered, on purpose: `execute_code` runs arbitrary Python by design, and the `command` target replaces every handler with a recording stub so that it is never reached.

## Three ways the targets run

1. **Seed replay, on every pull request.** `fuzz/seeds.py` holds the seeds, written out in code so the corpus is reproducible and holds no file of unknown origin. `tests/test_fuzz.py` replays every seed through its target. A target that stops loading, or a regression on a known input, fails the pull request that caused it.
2. **Property tests, on every pull request and nightly.** The same file drives each target with random and mutated bytes, and drives the oracles with structured values (JSON trees, zip files with hostile member names, versions built from parts) using Hypothesis. Pull requests run a fixed set of examples, so a red build is the change's fault. The nightly run draws 30 times as many, at random, on Ubuntu and Windows.
3. **Coverage-guided fuzzing, nightly and on related pull requests.** The nightly `Fuzz` workflow runs each target under Atheris for ten minutes. A pull request that touches the harness or the code under test runs each for 45 seconds. The corpus each run evolves is saved and restored, so every night starts from the last one's coverage. Atheris has no Windows build, which is why the property tests also run on Windows: the path checks are where the two systems differ most.

A finding opens an issue named for the target. The issue links the run and holds nothing else, which keeps the input out of notifications and search. It is not private: the repository is public, so anyone signed in to GitHub can read the run's log and download its artifact. Treat a nightly finding as public from the moment it is found, and fix it promptly.

## Running it

```sh
uv run pytest tests/test_fuzz.py                 # seeds and property tests
uv run python -m fuzz list                       # the targets
uv run python -m fuzz replay                     # every seed through every target
uv run python -m fuzz replay archive crash-1a2b  # one saved input through one target

# Linux, Python 3.12 or newer
uv sync --group fuzz
FUZZ_SECONDS=300 uv run --group fuzz python -m fuzz archive
uv run --group fuzz python -m fuzz coverage      # line coverage of the seeds (any OS)
```

To draw more examples locally, set `HYPOTHESIS_PROFILE=nightly`. The profiles are in `tests/conftest.py`: `dev` (the default), `ci` (selected by `CI`, a fixed set of examples) and `nightly`. On a machine you are also working on, leave `nightly` to the workflow.

## When a target fails

A finding becomes three things:

1. The fix.
2. A unit test that carries the input, in the test file for the module that was wrong.
3. The input as a seed in `fuzz/seeds.py`, so it is replayed on every pull request from then on.

If the oracle was wrong and the code was right, fix the oracle and say why in the commit.

If the fix has to wait (it touches Blender-dependent code, or it is a decision for the maintainer), the property test that shows it is marked `xfail(strict=True)` with the reason. It stays red-but-expected until the code is fixed, and strict mode fails the build the day it starts to pass, so the marker cannot be forgotten. Do not add the failing input to `fuzz/seeds.py` until it is fixed.

## Adding a target

1. Write the function in `fuzz/targets.py`. It takes bytes, returns None when the input was handled as documented, and raises otherwise. Put the oracle in a `check_*` helper so the property tests can call it with structured values.
2. Add it to `TARGETS`, give it seeds in `fuzz/seeds.py`, and name its dictionary in `fuzz/__main__.py` (a target with no entry in `DICTS` looks for `fuzz/dict/<target>.dict`).
3. Add it to the matrix in `.github/workflows/fuzz.yml` and to the module it exercises in `fuzz/coverage.json`.
4. Add a structured property test to `tests/test_fuzz.py` if random bytes are unlikely to reach the interesting inputs.

A new command type in `addon.py` also goes into `COMMAND_TYPES` in `fuzz/targets.py`; `test_command_table_matches_the_addon` fails until it does.

## Seed coverage

`fuzz/coverage.json` sets a minimum line coverage per module for a replay of the seeds alone. It is a floor under the corpus, not a goal: it catches a target that was unhooked or seeds that were deleted. The nightly run measures it and opens an issue when a module falls below its minimum; a pull request that runs the fuzz workflow fails instead. The percentages are low because `addon.py` and `server.py` are mostly Blender-dependent code and tool wrappers that no target reaches (see "What is covered").

| Module | Seed coverage, 2026-12-18 | Minimum |
|---|---|---|
| `install_addon.py` | 86% | 75% |
| `addon.py` | 47% | 28% |
| `server.py` | 30% | 22% |

## What the first run found

The harness was written on 2026-12-17. Fixed in the same change, each with a unit test and a seed:

- A colour with a `NaN` component passed `_normalize_rgba` (a range check written as "less than 0 or greater than 1" is false for NaN), and a `null`, a nested list or an integer too large for a float raised `TypeError` or `OverflowError` where the function documents `ValueError` (`server.py`).
- `_addon_staleness` compared version tuples of different lengths, so an add-on reporting `[1, 4]` was told it was out of date against server `1.4.0`. A version part of infinity (JSON `1e999`) raised `OverflowError` (`server.py`).
- `receive_full_response` tried to decode the bytes received so far on every chunk, so a multi-byte UTF-8 character cut in two by a chunk boundary failed the whole exchange. The add-on escapes non-ASCII today, which hides this; the fix keeps it hidden if that ever changes (`server.py`).
- `_version_key` took `int()`'s idea of a number: `-1`, `+4.1`, `1_0`, ` 4.1` and digits from other scripts counted as Blender version folders (`install_addon.py`).
- `download_sketchfab_model` and `get_sketchfab_model_preview` put the model uid into the API URL as given, so a uid of `../..` or `x?y=1` changed which endpoint was called with the user's token. The download also wrote the archive to `{temp_dir}/{uid}.zip`, so a uid with enough `../` wrote it outside the temporary folder. Both now refuse a uid that is not a plain token before any request (`_is_sketchfab_uid` in `addon.py`).
- `download_polyhaven_asset` joined every key of a model's `include` listing onto the temporary folder. A key such as `../../x` or an absolute path, which the vendor's reply controls, wrote outside the folder. Such a file is now skipped (`_path_inside` in `addon.py`).
- The add-on requested whatever URL a vendor's reply named: a Sketchfab thumbnail or download URL, a Poly Haven file or included-file URL, a Hyper3D Rodin download URL. A reply naming `http://`, `ftp://`, `file:` or a bare path was fetched as given. Each now has to be an absolute https URL with a host, or the method returns an error (a Poly Haven included file is skipped) and no request is made (`_is_https_url` in `addon.py`). The `provider` and `archive` oracles and a property test over hostile URLs check the Poly Haven and Sketchfab sites; the Hyper3D imports and the Hunyuan3D zip URL are covered by unit tests in `tests/test_addon_downloads.py`.

The first Atheris run, on the pull request that added the harness, found one more bug and two harness faults:

- `_process_bbox` raised `OverflowError` for a bbox mixing a float with an integer too large for a float. It now raises `ValueError` (`server.py`).
- The `command` oracle expected one answer per JSON value, but a bare number cut into pieces is several values (`33` is `3` and then `3`). The oracle now leaves bare numbers out; the server only sends objects.
- The `provider` sandbox picked the thumbnail request by how its URL looked, so a thumbnail URL of `htg` got the API reply instead of the image. It now goes by request order.

An independent review of the harness and the checks it guards found more, fixed with tests:

- The main Poly Haven model file was named after the last piece of its URL, so on Windows a URL ending in `..\..\evil.gltf` wrote outside the download folder. The name now comes from the URL path alone and must stay inside the folder (`_path_inside`).
- The https check covered only the first request: a redirect to `http://` or to an internal address was followed. Every vendor download now goes through `_https_get`, which follows redirects itself and checks each hop.
- The Hunyuan3D zip URL accepted `http://`, and its archive was extracted without the member check the Sketchfab import has. It now requires https and checks every member.
- A Hyper3D task or request id and a Poly Haven asset id went into a temporary file name or an API URL unchecked. They must now be plain tokens (`_is_plain_token`).
- The sandbox did not notice a write exactly one level above the unpack folder, and several call sites had no test that would fail if the check were removed (the Sketchfab preview uid, both Hyper3D imports, the integration toggles).

A second review found faults in the harness itself:

- The Hunyuan3D poll never reached its request: the sandbox left the two secrets as mocks, signing raised, and the oracle took the error for an answer. The sandbox now sets them and the oracle requires exactly one POST. That showed a reply that is not an object being passed on, which is now an error.
- The shared mocks kept a record of every call, so a long run grew with the number of inputs. The fake `requests` headers are a real dict and `reset_fake_bpy` clears the rest after each case.
- The `reply` oracle assumed each piece arrives in one read, so a valid reply followed by junk past the 8192-byte read size was reported as a finding. It now uses the reads that were made.
- The `versions` seeds did not reach the installer's minimum-version check. The target now runs `install-addon` itself over each folder listing.
- The `bounds` oracle multiplied the size by the scale factor in floats, which can round up to infinity when the target is the largest float there is (found by Atheris). It now uses exact fractions.

## Open findings

None. A finding whose fix has to wait is listed here with its `xfail(strict=True)` test.

Observations that are not asserted, because the intended behavior is unclear: a stream with two JSON commands in one read is never answered, since the add-on's buffer only clears when it parses as a single value; `target_size` of zero or less is passed through and scales the model to nothing or inside out; `_process_bbox` returns an all-int list of any length or sign unchanged.
