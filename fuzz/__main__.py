"""Run, replay and measure the fuzz targets.

    python -m fuzz list                     names of the targets
    python -m fuzz replay [target] [file]   run seeds, or one saved input, through a target
    python -m fuzz coverage [--check]       line coverage of the seeds against coverage.json;
                                            with --check, exit 1 when a module is under its minimum
    python -m fuzz <target>                 fuzz one target with Atheris (Linux, Python 3.12+)

Fuzzing reads FUZZ_SECONDS (default 60) and keeps its corpus in fuzz/.corpus/<target>
and its findings in fuzz/crashes/<target>.
"""

from __future__ import annotations

import json
import os
import sys
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent

# Inputs longer than this teach the fuzzer nothing new and slow every run.
MAX_LEN = {"archive": 16384}
DICTS = {
    "reply": "json",
    "command": "json",
    "provider": "json",
    "archive": "zip",
    "ids": "id",
    "args": "json",
    "versions": "version",
}


def _replay(names: list[str], files: list[str]) -> int:
    from fuzz.seeds import SEEDS
    from fuzz.targets import TARGETS

    failures = 0
    for name in names:
        inputs = [Path(f).read_bytes() for f in files] if files else SEEDS[name]
        for index, data in enumerate(inputs):
            try:
                TARGETS[name](data)
            except Exception:
                failures += 1
                label = files[index] if files else f"seed {index}"
                print(f"FAIL {name} ({label}, {len(data)} bytes)")
                traceback.print_exc()
        print(f"{name}: {len(inputs)} inputs")
    return 1 if failures else 0


def _coverage(check: bool) -> int:
    import coverage

    manifest = json.loads((HERE / "coverage.json").read_text(encoding="utf-8"))
    cov = coverage.Coverage(data_file=None, include=[str(REPO / "src" / "blendmcp" / "*")])
    cov.start()
    from fuzz.seeds import SEEDS
    from fuzz.targets import TARGETS

    for name, target in TARGETS.items():
        for data in SEEDS[name]:
            target(data)
    cov.stop()

    rows = []
    for file, entry in sorted(manifest["files"].items()):
        _, statements, _, missing, _ = cov.analysis2(str(REPO / file))
        total = len(statements)
        percent = round(100.0 * (total - len(missing)) / total, 1) if total else 100.0
        rows.append(
            {
                "file": file,
                "total": total,
                "percent": percent,
                "min": entry["minLineCoverage"],
                "targets": entry["targets"],
                "below": percent < entry["minLineCoverage"],
            }
        )
    report = {"rows": rows, "below": [row["file"] for row in rows if row["below"]]}
    out = HERE / "coverage-report"
    out.mkdir(exist_ok=True)
    (out / "fuzz-coverage.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    lines = [
        "| File | Lines | Covered by seeds | Minimum | Targets |",
        "|---|---|---|---|---|",
    ]
    for row in rows:
        flag = " (below)" if row["below"] else ""
        lines.append(
            f"| `{row['file']}` | {row['total']} | {row['percent']}%{flag} | {row['min']}% "
            f"| {', '.join(row['targets'])} |"
        )
    table = "\n".join(lines)
    (out / "fuzz-coverage.md").write_text(table + "\n", encoding="utf-8")
    print(table)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write("## Fuzz seed coverage\n\n" + table + "\n")
    return 1 if check and report["below"] else 0


def _fuzz(name: str) -> int:
    try:
        import atheris
    except ImportError:
        print(
            "Atheris is not installed. It runs on Linux with Python 3.12 or newer: "
            "uv sync --group fuzz. Everywhere else, use `python -m fuzz replay` and "
            "the Hypothesis tests in tests/test_fuzz.py."
        )
        return 2

    # Only our code and the pure-Python parsers it leans on get coverage feedback;
    # instrumenting everything the MCP SDK imports would bury that signal.
    watched = ["blendmcp", "fuzz", "json", "zipfile", "urllib", "pathlib", "posixpath", "ntpath"]
    with atheris.instrument_imports(include=watched):
        from fuzz.seeds import SEEDS
        from fuzz.targets import TARGETS

    if name not in TARGETS:
        print(f"Unknown target {name!r}. Targets: {', '.join(TARGETS)}")
        return 2
    corpus = HERE / ".corpus" / name
    seeds = HERE / ".seeds" / name
    crashes = HERE / "crashes" / name
    for folder in (corpus, seeds, crashes):
        folder.mkdir(parents=True, exist_ok=True)
    for index, data in enumerate(SEEDS[name]):
        (seeds / f"seed-{index:03d}").write_bytes(data)

    seconds = int(os.environ.get("FUZZ_SECONDS", "60"))
    args = [
        sys.argv[0],
        str(corpus),
        str(seeds),
        f"-max_total_time={seconds}",
        f"-artifact_prefix={crashes}{os.sep}",
        f"-max_len={MAX_LEN.get(name, 4096)}",
        "-timeout=20",
        "-rss_limit_mb=2048",
        "-print_final_stats=1",
    ]
    dictionary = HERE / "dict" / f"{DICTS.get(name, name)}.dict"
    if dictionary.is_file():
        args.append(f"-dict={dictionary}")
    atheris.Setup(args, TARGETS[name])
    atheris.Fuzz()
    return 0


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    command, rest = argv[0], argv[1:]
    if command == "list":
        from fuzz.targets import TARGETS

        print("\n".join(TARGETS))
        return 0
    if command == "replay":
        from fuzz.targets import TARGETS

        if rest and rest[0] not in TARGETS:
            print(f"Unknown target {rest[0]!r}. Targets: {', '.join(TARGETS)}")
            return 2
        return _replay(rest[:1] or list(TARGETS), rest[1:])
    if command == "coverage":
        return _coverage("--check" in rest)
    return _fuzz(command)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
