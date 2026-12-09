#!/usr/bin/env bash
# Publish a new forest-walk version and update the Homebrew formula.
#
#   scripts/release.sh 0.2.0
#
# It runs the tests, sets the version (forest_walk.py and herdr-plugin.toml), commits, tags vX.Y.Z, pushes, creates the
# GitHub release, and points the formula in davidivab/homebrew-tap at the new
# tarball. The tap's own CI then installs and tests the formula.
# Needs: git, gh (logged in), python3, curl, shasum.
set -euo pipefail

REPO="davidivab/forest-walk"
TAP="davidivab/homebrew-tap"
FORMULA="Formula/forest-walk.rb"
# Public identity for the tap commit, so a work email never lands in it.
TAP_AUTHOR=(-c user.name=davidivab -c user.email=3985796+davidivab@users.noreply.github.com)

version="${1:-}"
if [[ ! "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "usage: scripts/release.sh X.Y.Z" >&2
  exit 2
fi
tag="v$version"

cd "$(git rev-parse --show-toplevel)"

[[ "$(git branch --show-current)" == "main" ]] || { echo "release from main" >&2; exit 1; }
[[ -z "$(git status --porcelain)" ]] || { echo "commit or stash your changes first" >&2; exit 1; }
git fetch -q origin main --tags
[[ "$(git rev-parse HEAD)" == "$(git rev-parse origin/main)" ]] || { echo "main is not in sync with origin/main" >&2; exit 1; }
if git rev-parse -q --verify "refs/tags/$tag" >/dev/null; then
  echo "tag $tag already exists" >&2
  exit 1
fi

current="$(python3 -c 'import re,sys; print(re.search(r"^__version__ = \"(.+)\"", open("forest_walk.py").read(), re.M).group(1))')"
newest="$(printf '%s\n%s\n' "$current" "$version" | sort -t. -k1,1n -k2,2n -k3,3n | tail -1)"
if [[ "$version" == "$current" || "$newest" != "$version" ]]; then
  echo "new version $version must be greater than $current" >&2
  exit 1
fi

echo "==> tests"
python3 -m unittest discover -s tests

echo "==> $current -> $version"
python3 - "$version" <<'PY'
import re, sys
for path, pattern, line in (
    ("forest_walk.py", r'^__version__ = ".*"$', f'__version__ = "{sys.argv[1]}"'),
    ("herdr-plugin.toml", r'^version = ".*"$', f'version = "{sys.argv[1]}"'),
):
    text = open(path).read()
    text, count = re.subn(pattern, line, text, count=1, flags=re.M)
    assert count == 1, f"version line not found in {path}"
    open(path, "w").write(text)
PY
git commit -qam "chore: release $tag"
git tag -a "$tag" -m "forest-walk $version"
git push -q origin main "$tag"

echo "==> GitHub release"
gh release create "$tag" --repo "$REPO" --title "forest-walk $version" --generate-notes

echo "==> tarball checksum"
url="https://github.com/$REPO/archive/refs/tags/$tag.tar.gz"
sha=""
for _ in 1 2 3 4 5 6; do
  if sha="$(curl -fsSL "$url" | shasum -a 256 | cut -d' ' -f1)" && [[ -n "$sha" ]]; then
    break
  fi
  sleep 5
done
[[ -n "$sha" ]] || { echo "could not download $url" >&2; exit 1; }

echo "==> Homebrew formula"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
gh repo clone "$TAP" "$work/tap" -- -q
python3 - "$work/tap/$FORMULA" "$url" "$sha" <<'PY'
import re, sys
path, url, sha = sys.argv[1:]
text = open(path).read()
text, n1 = re.subn(r'^  url ".*"$', f'  url "{url}"', text, count=1, flags=re.M)
text, n2 = re.subn(r'^  sha256 ".*"$', f'  sha256 "{sha}"', text, count=1, flags=re.M)
assert n1 == 1 and n2 == 1, "url or sha256 line not found in the formula"
open(path, "w").write(text)
PY
git -C "$work/tap" "${TAP_AUTHOR[@]}" commit -qam "feat: forest-walk $version"
git -C "$work/tap" push -q

echo "done: $tag released; the tap CI now installs and tests the formula:"
echo "  https://github.com/$TAP/actions"
