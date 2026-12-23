#!/bin/sh
# Build a clean single-commit public repository from the current HEAD tree.
#
#   sh ops/public_export.sh /path/to/agentsave-public
#
# The export carries the tracked tree only (no history, no ignored files), starts a
# fresh Git history and scans the result for personal paths, names and probes.
# Set PUBLIC_AUTHOR_NAME / PUBLIC_AUTHOR_EMAIL to choose the public commit identity;
# otherwise the local git config is used.
set -eu
cd "$(dirname "$0")/.."
dest=${1:?usage: ops/public_export.sh /path/to/empty-dir}
if [ -e "$dest" ] && [ -n "$(ls -A "$dest" 2>/dev/null)" ]; then
    echo "destination exists and is not empty: $dest" >&2
    exit 2
fi
name=${PUBLIC_AUTHOR_NAME:-$(git config user.name || true)}
email=${PUBLIC_AUTHOR_EMAIL:-$(git config user.email || true)}
if [ -z "$name" ] || [ -z "$email" ]; then
    echo "set PUBLIC_AUTHOR_NAME and PUBLIC_AUTHOR_EMAIL (or git config user.name/email)" >&2
    exit 2
fi
mkdir -p "$dest"
git archive HEAD | tar -x -C "$dest"
if [ -n "$(git status --porcelain)" ]; then
    echo "note: working tree has uncommitted changes; the export is HEAD only" >&2
fi
# private-string scan: LICENSE files carry the copyright holder name on purpose,
# and ops/ holds the scan patterns themselves
hits=$(grep -rnE "/home/|Triska|<hermes-home>|970 EVO|ungoogled" "$dest" --exclude=LICENSE --exclude-dir=.git --exclude-dir=ops || true)
if [ -n "$hits" ]; then
    echo "private strings found in export:" >&2
    echo "$hits" >&2
    exit 1
fi
cd "$dest"
git init -q -b main
git add -A
git -c user.name="$name" -c user.email="$email" commit -q -m "AgentSave $(sed -n 's/^__version__ = "\(.*\)"$/\1/p' agentsave/__init__.py)"
git log --oneline
echo "clean export ready at $dest (nothing pushed)"
