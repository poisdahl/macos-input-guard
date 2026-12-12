#!/bin/sh
set -eu

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
install_dir=${INPUT_GUARD_INSTALL_DIR:-"$HOME/.local/bin"}

mkdir -p "$install_dir"
CDPATH= cd -P -- "$install_dir"
check_destination() {
    if [ -d ./input-guard ]; then
        echo "Refusing to install over a directory: $install_dir/input-guard" >&2
        exit 1
    fi
}
check_destination
if /usr/bin/pgrep -u "$(id -u)" -x input-guard >/dev/null 2>&1; then
    echo 'Stop your running input-guard process before installing an update.' >&2
    exit 1
fi

# Keep the build, including the module cache, private to this invocation.
# Use the destination filesystem so the verified file itself can be renamed.
umask 077
stage_dir=$(/usr/bin/mktemp -d ./.input-guard.XXXXXXXX)
trap '/bin/rm -rf "$stage_dir"' EXIT
trap 'exit 1' HUP INT TERM
INPUT_GUARD_BUILD_DIR="$stage_dir" "$project_dir/scripts/build.sh"
staged_binary="$stage_dir/input-guard"
if [ ! -f "$staged_binary" ] || [ -L "$staged_binary" ]; then
    echo 'Build did not produce a regular executable.' >&2
    exit 1
fi
/bin/chmod 755 "$staged_binary"
/usr/bin/codesign --verify --strict "$staged_binary"
# Compilation may take minutes; a guard could have started in the meantime.
if /usr/bin/pgrep -u "$(id -u)" -x input-guard >/dev/null 2>&1; then
    echo 'An input-guard started during the build; update was not installed.' >&2
    exit 1
fi
check_destination
/bin/mv -f "$staged_binary" ./input-guard
printf 'Installed %s. No guard, login item or service was started.\n' "$install_dir/input-guard"
# macOS /bin/sh can split UTF-8 bytes when formatting a path with %q.
quoted_path=$(printf '%s\n' "$install_dir/input-guard" | sed "s/'/'\\\\''/g")
printf "First check compatibility with: '%s' trial 15\n" "$quoted_path"
