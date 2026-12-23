# Release checklist (maintainer steps; uploads are external)

```sh
cd ~/Documents/AgentSave
python3 -I ops/commercial_gate.py             # build, clean-venv smoke, hygiene, lint, full tests -> dist/
node --test web/                              # byte-parity tests (Python fixture oracle)
(cd web && npm pack --dry-run)                # agentsave-slot-<v>.tgz
git tag -a v<v> -m "agentsave <v>"
sh ops/public_export.sh /path/to/clean-repo   # clean single-commit public tree, verified for private strings
```

PyPI (token in `~/.config/pypi/env` as `TWINE_PASSWORD`, file mode 600; never in chat, logs or git):

```sh
. ~/.config/pypi/env && python3 -m twine upload dist/agentsave-<v>-py3-none-any.whl dist/agentsave-<v>.tar.gz
python3 -m venv /tmp/vv && /tmp/vv/bin/pip install agentsave==<v> && /tmp/vv/bin/agentsave --version
```

npm (token in `~/.npmrc`, file mode 600):

```sh
cd web && npm publish --access public && npm view agentsave-slot version
```

GitHub: `Aeolian-Labs/agentsave` — push `main` and the `v<v>` tag from the clean export; the Actions `ci` badge in README points there.

After any publish: bump the README version line and `web/package.json` version, retag, rerun the gate.
