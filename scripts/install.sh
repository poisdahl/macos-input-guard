#!/bin/sh
set -eu

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
build_dir=${INPUT_GUARD_BUILD_DIR:-"$project_dir/.build"}
install_dir=${INPUT_GUARD_INSTALL_DIR:-"$HOME/.local/bin"}

# Resolve both directories before comparing them. Creating one can also
# create the other's executable path, or make a path through ".." valid.
mkdir -p "$build_dir" "$install_dir"
if [ -d "$install_dir/input-guard" ]; then
    echo "Refusing to install over a directory: $install_dir/input-guard" >&2
    exit 1
fi
if [ -d "$build_dir/input-guard" ]; then
    echo "Refusing to build over a directory: $build_dir/input-guard" >&2
    exit 1
fi
if [ "$build_dir" -ef "$install_dir" ] || [ "$build_dir/input-guard" -ef "$install_dir/input-guard" ]; then
    echo 'Build and install must use separate directories and executable files.' >&2
    exit 1
fi
if /usr/bin/pgrep -u "$(id -u)" -x input-guard >/dev/null 2>&1; then
    echo 'Stop your running input-guard process before installing an update.' >&2
    exit 1
fi
"$project_dir/scripts/build.sh"
staged_binary=$(mktemp "$install_dir/.input-guard.XXXXXX")
trap 'rm -f "$staged_binary"' EXIT HUP INT TERM
/usr/bin/install -m 755 "$build_dir/input-guard" "$staged_binary"
/usr/bin/codesign --verify --strict "$staged_binary"
# Compilation may take minutes; a guard could have started in the meantime.
if /usr/bin/pgrep -u "$(id -u)" -x input-guard >/dev/null 2>&1; then
    echo 'An input-guard started during the build; update was not installed.' >&2
    exit 1
fi
/bin/mv -f "$staged_binary" "$install_dir/input-guard"
printf 'Installed %s. No guard, login item or service was started.\n' "$install_dir/input-guard"
# macOS /bin/sh can split UTF-8 bytes when formatting a path with %q.
quoted_path=$(printf '%s\n' "$install_dir/input-guard" | sed "s/'/'\\\\''/g")
printf "First check compatibility with: '%s' trial 15\n" "$quoted_path"
