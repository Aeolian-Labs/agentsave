#!/usr/bin/python3
"""AgentSave commercial release gate. Offline, deterministic, stdlib runtime.

Every check prints PASS/FAIL <id>: <detail>. Exit 0 only when all pass.
Run: /usr/bin/python3 -I ops/commercial_gate.py
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PY = os.environ.get("AGENTSAVE_PY", "/usr/bin/python3")
RUFF = Path.home() / ".local/bin/ruff"
if not RUFF.exists():
    RUFF = Path(shutil.which("ruff") or "/nonexistent/ruff")
FAILS: list[str] = []


def check(ok: bool, cid: str, detail: str = "") -> bool:
    print(("PASS " if ok else "FAIL ") + cid + (": " + detail if detail else ""), flush=True)
    if not ok:
        FAILS.append(cid)
    return ok


def run(cmd: list[str] | str, *, cwd: Path = REPO, timeout: int = 300, stdin: bytes | None = None,
        shell: bool = False, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=False, cwd=str(cwd), capture_output=True, timeout=timeout, input=stdin, stdin=None if stdin is not None else subprocess.DEVNULL, shell=shell, env=env)


def main() -> int:
    t0 = time.monotonic()

    # ── 1. required product files ────────────────────────────────────────────────
    for name in ("pyproject.toml", "README.md", "docs/FORMAT.md", "docs/CORE.md", "CHANGELOG.md"):
        check((REPO / name).is_file() and (REPO / name).stat().st_size > 0, "file." + name)
    check(any(REPO.glob("LICENSE*")), "file.LICENSE", "LICENSE or LICENSE.md")

    # ── 2. version consistency ───────────────────────────────────────────────────
    version = ""
    try:
        proj = tomllib.loads((REPO / "pyproject.toml").read_text())["project"]
        declared = str(proj.get("version") or "")
        r = run([PY, "-I", "-c", "import sys; sys.path.insert(0,'.'); import agentsave; print(agentsave.__version__)"], timeout=60)
        got = r.stdout.decode().strip() if r.returncode == 0 else r.stderr.decode()[-200:]
        if declared:
            version = declared
            check(got == version, "version.api", f"api={got!r} pyproject={version!r}")
        else:
            version = got
            check(bool(version) and "version" in proj.get("dynamic", []), "version.dynamic", f"api={got!r}")
    except Exception as exc:  # noqa: BLE001
        check(False, "version.pyproject", repr(exc))
    if version:
        check(bool(re.match(r"^\d+\.\d+\.\d+$", version)), "version.semver", version)
        check("__all__" in (REPO / "agentsave" / "__init__.py").read_text(), "api.__all__", "explicit export list")
        ch = (REPO / "CHANGELOG.md").read_text()
        check(version in ch, "version.changelog", f"CHANGELOG mentions {version}")

    # ── 3. docs carry the commercial contract ────────────────────────────────────
    fmt = (REPO / "docs/FORMAT.md").read_text() if (REPO / "docs/FORMAT.md").is_file() else ""
    check(bool(re.search(r"(?im)^.*format version\s*[:=]?\s*\d+", fmt)), "docs.format_version", "FORMAT.md states 'Format version: N'")
    rd = (REPO / "README.md").read_text() if (REPO / "README.md").is_file() else ""
    for needle, cid in (("pip install", "docs.readme_install"), ("--version", "docs.readme_version")):
        check(needle in rd, cid)
    # local markdown links in README and docs resolve relative to their file
    broken = []
    for md in [REPO / "README.md", *sorted((REPO / "docs").glob("*.md"))]:
        for target in re.findall(r"\]\(([^)\s]+)\)", md.read_text()):
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            group = target.split("#")[0]
            if group and not (md.parent / group).exists():
                broken.append(f"{md.name}:{target}")
    check(not broken, "docs.links", ", ".join(broken[:5]))
    # public docs carry no personal or internal references
    priv = []
    for md in [REPO / "README.md", *sorted((REPO / "docs").glob("*.md"))]:
        text = md.read_text()
        for pat in ("Triska", "/home/", "<hermes-home>", "970 EVO", "ungoogled", "SALE.md", "LAUNCH.md", "CORE-V1"):
            if pat in text:
                priv.append(f"{md.name}:{pat}")
    check(not priv, "docs.no_private", ", ".join(priv[:5]))

    # ── 4. build wheel + sdist offline ──────────────────────────────────────────
    dist = REPO / "dist"
    if dist.exists():
        for f in list(dist.glob("agentsave-*")):
            f.unlink()
    r = run([PY, "-m", "build", "--wheel", "--sdist", "--outdir", str(dist), "--no-isolation"], timeout=240)
    check(r.returncode == 0, "build.dist", (r.stderr or r.stdout).decode()[-300:] if r.returncode else "")
    wheels = sorted(dist.glob("agentsave-*.whl")) if dist.is_dir() else []
    sdists = sorted(dist.glob("agentsave-*.tar.gz")) if dist.is_dir() else []
    check(len(wheels) == 1 and version and wheels[0].name == f"agentsave-{version}-py3-none-any.whl", "build.wheel_name",
          ",".join(w.name for w in wheels) or "none")
    check(len(sdists) == 1 and version and sdists[0].name == f"agentsave-{version}.tar.gz", "build.sdist_name",
          ",".join(s.name for s in sdists) or "none")
    if not wheels:
        return summary(t0)

    # ── 5. wheel contents: product only ─────────────────────────────────────────
    with zipfile.ZipFile(wheels[0]) as z:
        names = z.namelist()
        meta = z.read(next(n for n in names if n.endswith(".dist-info/METADATA"))).decode()
    banned = ("private/", "experiments/", "tests/", "ops/", ".git/", "dist/")
    hits = [n for n in names if n.startswith(banned) or "/private/" in n or "/experiments/" in n or "/tests/" in n]
    check(not hits, "wheel.no_private", ",".join(hits[:5]))
    check(any(n == "agentsave/__init__.py" for n in names) and "agentsave/__main__.py" in names, "wheel.package")
    check("Name: agentsave" in meta and f"Version: {version}" in meta, "wheel.metadata")
    bad = []
    with zipfile.ZipFile(wheels[0]) as z:
        for n in names:
            if n.endswith((".py", "METADATA", ".md")):
                text = z.read(n).decode("utf-8", errors="replace")
                for pat in ("/home/", "Triska", "Chris", "<hermes-home>", "970 EVO", "ungoogled"):
                    if pat in text:
                        bad.append(f"{n}:{pat}")
    check(not bad, "wheel.no_private_strings", ", ".join(bad[:5]))

    # ── 6. sdist excludes research, rebuilds to the same module set ─────────────
    with tarfile.open(sdists[0]) as tf:
        snames = [n.split("/", 1)[1] if "/" in n else n for n in tf.getnames()]
    root = f"agentsave-{version}/"
    banned_s = [n for n in snames if n.startswith(("private", "experiments", "dist")) or "/private" in n or "/experiments" in n]
    check(not banned_s, "sdist.clean", ",".join(banned_s[:5]))
    check(any(n == "pyproject.toml" for n in snames) and any(n == "agentsave/__init__.py" for n in snames), "sdist.contents")

    with tempfile.TemporaryDirectory(prefix="asve-gate-") as td:
        tmp = Path(td)
        with tarfile.open(sdists[0]) as tf:
            tf.extractall(tmp, filter="data")
        src = tmp / root
        rb = run([PY, "-m", "build", "--wheel", "--outdir", str(tmp / "w"), "--no-isolation"], cwd=src, timeout=240)
        copy_ok = False
        if rb.returncode == 0:
            rw = next((tmp / "w").glob("agentsave-*.whl"), None)
            if rw:
                with zipfile.ZipFile(rw) as z2:
                    py_w = sorted(n for n in names if n.endswith(".py"))
                    py_s = sorted(n for n in z2.namelist() if n.endswith(".py"))
                copy_ok = py_w == py_s
        check(copy_ok, "sdist.rebuild_parity", "" if copy_ok else (rb.stderr or rb.stdout).decode()[-200:])

        # ── 7. clean venv install from the wheel, no network ────────────────────
        venv = tmp / "venv"
        rv = run([PY, "-m", "venv", str(venv)], timeout=120)
        check(rv.returncode == 0, "venv.create")
        vpy = venv / "bin" / "python"
        rv = run([str(vpy), "-m", "pip", "install", "--no-index", "--find-links", str(dist), f"agentsave=={version}"], timeout=180)
        check(rv.returncode == 0, "venv.install_wheel", (rv.stderr or rv.stdout).decode()[-300:] if rv.returncode else "")
        cli = venv / "bin" / "agentsave"
        check(cli.exists(), "venv.console_script")
        if cli.exists():
            r = run([str(cli), "--version"], timeout=30)
            out = r.stdout.decode().strip()
            check(r.returncode == 0 and out in (version, f"agentsave {version}") and version in out, "cli.version", out)
            for args, cid in ((["demo"], "cli.demo"), (["host-demo"], "cli.host_demo"),
                              (["host-demo", "--trace"], "cli.host_demo_trace"),
                              (["timeline-demo"], "cli.timeline_demo")):
                r = run([str(cli), *args], timeout=180)
                check(r.returncode == 0, cid, (r.stderr or r.stdout).decode()[-200:] if r.returncode else "")
            w = tmp / "work"
            w.mkdir()
            shutil.copy(REPO / "examples/harbor.json", w / "harbor.json")
            shutil.copy(REPO / "examples/revision.json", w / "revision.json")
            r = run([str(cli), "save", "morning.asav"], cwd=w, stdin=(w / "harbor.json").read_bytes(), timeout=60)
            check(r.returncode == 0 and (w / "morning.asav").is_file(), "cli.save", r.stderr.decode()[-200:])
            r2 = run([str(cli), "save", "morning.asav"], cwd=w, stdin=(w / "harbor.json").read_bytes(), timeout=60)
            check(r2.returncode == 2, "cli.save_no_clobber", f"exit {r2.returncode}")
            r = run([str(cli), "verify", "morning.asav"], cwd=w, timeout=60)
            check(r.returncode == 0, "cli.verify")
            r = run([str(cli), "recall", "morning.asav", "route"], cwd=w, timeout=60)
            check(r.returncode == 0 and b"bridge" in r.stdout, "cli.recall")
            r = run([str(cli), "recall", "morning.asav", "route", "--source", "field"], cwd=w, timeout=60)
            check(r.returncode == 0 and b"ferry" in r.stdout, "cli.recall_source")
            r = run([str(cli), "fork", "morning.asav", "noon.asav"], cwd=w, stdin=(w / "revision.json").read_bytes(), timeout=60)
            check(r.returncode == 0 and (w / "noon.asav").is_file(), "cli.fork")
            r = run([str(cli), "restore", "noon.asav", "--full"], cwd=w, timeout=60)
            check(r.returncode == 0, "cli.restore")
            r = run([str(cli), "recall", "noon.asav", "route"], cwd=w, timeout=60)
            check(r.returncode == 0 and b"rail" in r.stdout, "cli.recall_latest")
            r = run([str(cli), "recall", "noon.asav", "route", "--as-of", "2040-05-03T10:00:00Z"], cwd=w, timeout=60)
            check(r.returncode == 0 and b"ferry" in r.stdout and b"rail" not in r.stdout, "cli.recall_as_of")
            r = run([str(vpy), "-c", "import agentsave as a; print(a.__version__); [getattr(a, n) for n in ('save','restore','recall','verify','fork','core','life','evidence','hermes','extract')]"], timeout=60)
            check(r.returncode == 0, "api.imports", r.stderr.decode()[-200:])
            shutil.copy(REPO / "examples/profile.json", w / "profile.json")
            shutil.copy(REPO / "examples/notes.txt", w / "notes.txt")
            r = run([str(cli), "core", "export", "--profile", "profile.json", "--notes", "notes.txt", "--out", "agent.core", "--at", "2026-12-01T00:00:00Z"], cwd=w, timeout=60)
            check(r.returncode == 0 and (w / "agent.core").is_dir(), "cli.core_export", r.stderr.decode()[-200:])
            r = run([str(cli), "core", "verify", "agent.core"], cwd=w, timeout=60)
            check(r.returncode == 0 and b"Example Agent" in r.stdout, "cli.core_verify", r.stderr.decode()[-200:])
            r = run([str(cli), "core", "restore", "agent.core", "copy.core"], cwd=w, timeout=60)
            check(r.returncode == 0 and (w / "copy.core").is_dir(), "cli.core_restore", r.stderr.decode()[-200:])
            r = run([str(cli), "core", "accept", "agent.core", "P2", "--text", "second policy"], cwd=w, timeout=60)
            r2 = run([str(cli), "core", "settle", "agent.core"], cwd=w, timeout=60)
            check(r.returncode == 0 and r2.returncode == 0, "cli.core_policy", (r.stderr + r2.stderr).decode()[-200:])
            r = run([str(cli), "core", "trace", "agent.core", "1"], cwd=w, timeout=60)
            check(r.returncode == 0, "cli.core_trace", r.stderr.decode()[-200:])
        r = run([str(vpy), "-m", "agentsave", "--version"], timeout=30)
        check(r.returncode == 0 and version in r.stdout.decode(), "cli.module_entry", r.stdout.decode().strip())

    # ── 7b. checksums for the published artifacts ───────────────────────────────
    import hashlib
    dist_files = [wheels[0], sdists[0]]
    sums = "".join(f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.name}\n" for f in dist_files)
    (dist / "SHA256SUMS").write_text(sums)
    r = run(["sha256sum", "--strict", "-c", "SHA256SUMS"], cwd=dist, timeout=60)
    check(r.returncode == 0, "dist.sha256sums", (r.stderr or r.stdout).decode().strip()[-160:])

    # ── 8. lint + full test roster ──────────────────────────────────────────────
    if RUFF.exists():
        r = run([str(RUFF), "check", "--no-cache", "agentsave", "tests"], timeout=120)
        check(r.returncode == 0, "lint.ruff", (r.stdout or r.stderr).decode()[-300:] if r.returncode else "")
    r = run([PY, "-BS", "-m", "unittest", "discover", "-s", "tests"], timeout=700)
    tail = r.stderr.decode(errors="replace").strip().splitlines()
    last = " | ".join(tail[-3:]) if tail else ""
    m = re.search(r"Ran (\d+) tests", "\n".join(tail))
    check(r.returncode == 0 and "OK" in "\n".join(tail), "tests.full", f"{m.group(1) if m else '?'} tests :: {last[-160:]}")

    return summary(t0)


def summary(t0: float) -> int:
    print(f"gate {time.monotonic() - t0:.0f}s fails={len(FAILS)} {','.join(FAILS)}", flush=True)
    if FAILS:
        print("NEXT: fix the FAIL lines above — names use prefix.thing; details carry the exact reason.", flush=True)
        return 1
    print("ALL CHECKS PASSED", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
