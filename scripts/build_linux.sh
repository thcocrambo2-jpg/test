#!/usr/bin/env bash
#
# Run a make target in the Linux build environment: Ubuntu 24.04 in Docker
# (docker/Dockerfile.build) plus the Python 3.12 venv in .venv-build/.
# Both are created on first use. See docs/releasing/build-linux.md.
#
#   scripts/build_linux.sh setup      create/update the environment only
#   scripts/build_linux.sh check      verify credentials, publish nothing
#   scripts/build_linux.sh compile    build dist/ember, publish nothing
#   scripts/build_linux.sh publish    upload the dist/ember already built
#   scripts/build_linux.sh release    compile, then publish to "stable"
#
# Any other make target works too, e.g.  promote SHA=<sha256>.
# EMBER_BUILD_CHANNEL=beta is passed through.
set -euo pipefail

cd "$(dirname "$0")/.."
ROOT="$PWD"
VENV="$ROOT/.venv-build"
IMAGE="ember-build:ubuntu24.04"

[[ $# -gt 0 ]] || set -- help

# From stdin, so the checkout (and its .env files) is never sent as context.
docker build -q -t "$IMAGE" - < docker/Dockerfile.build >/dev/null

# Same path inside as outside, because a venv hard-codes its own location.
# As the calling user, so dist/ does not come out owned by root. HOME sits
# in the venv dir so the Nuitka and ccache caches survive between runs.
mkdir -p "$VENV/home"
run() {
    docker run --rm --init \
        --user "$(id -u):$(id -g)" \
        -v "$ROOT:$ROOT" -w "$ROOT" \
        -e HOME="$VENV/home" \
        -e PATH="$VENV/bin:/usr/local/bin:/usr/bin:/bin" \
        -e PYTHON="$VENV/bin/python" \
        -e EMBER_BUILD_CHANNEL \
        "$IMAGE" "$@"
}

# Every run, not only the first: build.sh checks that the packages import,
# not that their versions still satisfy requirements.txt.
[[ -f "$VENV/pyvenv.cfg" ]] || run /usr/bin/python3 -m venv "$VENV"
run "$VENV/bin/python" -m pip install -q --disable-pip-version-check \
    -r requirements.txt "nuitka[onefile]" zstandard

[[ "$1" == "setup" ]] && { echo "Build environment ready: $VENV"; exit 0; }

run make "$@"
