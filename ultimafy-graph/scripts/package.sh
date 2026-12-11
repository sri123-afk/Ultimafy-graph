#!/usr/bin/env bash
# package.sh - Build distribution bundles for ultimafy-graph. Works from any cwd.
# Output: <repo>/dist/ultimafy-graph.{tar.gz,zip,skill} + checksums.sha256
set -euo pipefail

# Stop macOS tar/zip from adding AppleDouble "._*" files (extended attributes,
# e.g. com.apple.provenance) to the archives. No effect on Linux.
export COPYFILE_DISABLE=1

SKILL_PATH="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SKILL_NAME="$(basename "$SKILL_PATH")"
REPO_ROOT="$(dirname "$SKILL_PATH")"
OUTPUT_DIR="$REPO_ROOT/dist"
EXCLUDES=(--exclude='.DS_Store' --exclude='._*' --exclude='__MACOSX' --exclude='__pycache__' --exclude='*.pyc' \
          --exclude='.ultima' --exclude='.ultimafy' --exclude='.codegraph' --exclude='graphify-out')

echo "Building ${SKILL_NAME} bundles from ${SKILL_PATH}..."
mkdir -p "$OUTPUT_DIR"
rm -f "$OUTPUT_DIR/${SKILL_NAME}".{tar.gz,zip,skill} "$OUTPUT_DIR/checksums.sha256"

# Quick self-test before shipping: verifier canary, ug.py test suite, and ug.py on the skill itself
python3 "$SKILL_PATH/scripts/verify_citations.py" --canary >/dev/null
python3 -m unittest discover -s "$REPO_ROOT/tests" -q
python3 "$SKILL_PATH/scripts/ug.py" --root "$SKILL_PATH" >/dev/null
rm -rf "$SKILL_PATH/.ultimafy"

# Store a neutral owner (root, uid 0) instead of the local account name, so the
# archive does not reveal who built it. Extracting as a normal user ignores it.
if tar --version 2>/dev/null | grep -q 'GNU tar'; then
  OWNER_FLAGS=(--owner=0 --group=0 --numeric-owner)
else
  OWNER_FLAGS=(--uid 0 --gid 0 --uname root --gname root)
fi

# tarball contains the top-level <skill>/ folder (extract into a skills dir)
tar -czf "$OUTPUT_DIR/${SKILL_NAME}.tar.gz" "${OWNER_FLAGS[@]}" "${EXCLUDES[@]}" -C "$REPO_ROOT" "$SKILL_NAME"

# zip / .skill also contain the top-level folder, matching the tarball layout.
# -X leaves out Unix uid/gid and other extra attributes.
(cd "$REPO_ROOT" && zip -r -q -X "$OUTPUT_DIR/${SKILL_NAME}.zip" "$SKILL_NAME" \
    -x '*.DS_Store' '*/._*' '._*' '*__MACOSX*' '*__pycache__*' '*.pyc' '*/.ultima/*' '*/.ultimafy/*' '*/.codegraph/*' '*/graphify-out/*')
cp "$OUTPUT_DIR/${SKILL_NAME}.zip" "$OUTPUT_DIR/${SKILL_NAME}.skill"

# Fail the build if any OS junk or a real owner name slipped in. Python is used because macOS `tar -t`
# hides "._*" entries when listing, so they cannot be spotted with tar itself.
python3 - "$OUTPUT_DIR/${SKILL_NAME}.tar.gz" "$OUTPUT_DIR/${SKILL_NAME}.zip" <<'PY'
import sys, tarfile, zipfile
def junk(name):
    base = name.rstrip('/').split('/')[-1]
    return base.startswith('._') or base in ('.DS_Store', '__MACOSX') or '__MACOSX/' in name
tar_path, zip_path = sys.argv[1], sys.argv[2]
with tarfile.open(tar_path) as t:
    members = t.getmembers()
    bad = [m.name for m in members if junk(m.name)]
    bad += [f"{m.name} (owner {m.uname or m.uid})" for m in members
            if m.uid != 0 or m.uname not in ("", "root") or m.gname not in ("", "root")]
with zipfile.ZipFile(zip_path) as z:
    bad += [n for n in z.namelist() if junk(n)]
if bad:
    sys.exit("package.sh: OS junk or owner info found in archives:\n  " + "\n  ".join(bad))
PY

(cd "$OUTPUT_DIR" && shasum -a 256 "${SKILL_NAME}".tar.gz "${SKILL_NAME}".zip "${SKILL_NAME}".skill > checksums.sha256)
ls -lh "$OUTPUT_DIR"
cat "$OUTPUT_DIR/checksums.sha256"
