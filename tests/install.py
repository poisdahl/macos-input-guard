# SPDX-License-Identifier: MIT
"""Exercise disposable copies of both scripts with offline build tool fixtures."""

import os
from pathlib import Path
import shlex
import stat
import subprocess
import sys
import tempfile
import unittest


def identity(path):
    info = path.stat()
    return f"{info.st_dev}:{info.st_ino}"


def fixture_tool(name, args):
    root = Path(os.environ["FIXTURE"])
    failure = os.environ["FAILURE"]
    if name == "swiftc":
        output = Path(args[args.index("-o") + 1]).resolve()
        cache = Path(args[args.index("-module-cache-path") + 1]).resolve()
        assert args[args.index("-target") + 1] == "arm64-apple-macosx13.0"
        assert cache == output.parent / "module-cache" and cache.is_dir()
        if "STANDALONE" not in os.environ:
            for directory in (output.parent, cache):
                assert directory.stat().st_uid == os.getuid()
                assert stat.S_IMODE(directory.stat().st_mode) == 0o700
            assert not output.exists() and not any(cache.iterdir())
        (root / "stage").write_text(str(output.parent))
        (cache / "module").write_bytes(b"temporary")
        output.write_bytes(b"new build")
        if failure == "compile":
            sys.exit(42)
        if failure == "late directory":
            (output.parent.parent / "input-guard").mkdir()
    elif name == "codesign" and "--verify" in args:
        assert "--strict" in args
        binary = Path(args[-1])
        assert binary.read_bytes() == b"new build"
        trace = root / "verified"
        step = "final verify" if trace.exists() else "build verify"
        with trace.open("a") as log:
            print(identity(binary), file=log)
        if failure == step:
            sys.exit(43)


class Installer(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="input guard ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.scripts = self.root / "scripts"
        self.scripts.mkdir()
        # Keep production tool paths fixed. Substitute only in disposable copies.
        for script in ("build.sh", "install.sh"):
            source = (Path(__file__).resolve().parents[1] / "scripts" / script).read_text()
            source = source.replace("/usr/bin/xcode-select", "true")
            source = source.replace("/usr/bin/pgrep", "false")
            source = source.replace("/bin/mv", "fixture_move")
            source = source.replace("set -eu", """set -eu
fixture_move() {
    if [ "$FAILURE" = move ]; then return 44; fi
    /bin/mv "$@"
}""")
            for tool in ("swiftc", "codesign"):
                stub = shlex.join([sys.executable, str(Path(__file__).resolve()), tool])
                source = source.replace("/usr/bin/" + tool, stub)
            copy = self.scripts / script
            copy.write_text(source)
            copy.chmod(0o700)
        self.target = self.root / "Øystein's tools"
        self.binary = self.target / "input-guard"
        self.stage = self.root / "stage"
        self.verified = self.root / "verified"

    def run_script(self, build=None, failure="", standalone=False):
        for record in (self.stage, self.verified):
            record.unlink(missing_ok=True)
        env = dict(PATH="/usr/bin:/bin", HOME=str(self.root), FIXTURE=str(self.root),
                   INPUT_GUARD_ARCH="arm64", INPUT_GUARD_INSTALL_DIR=str(self.target),
                   FAILURE=failure)
        if build is not None:
            env["INPUT_GUARD_BUILD_DIR"] = str(build)
        if standalone:
            env["STANDALONE"] = "1"
        script = self.scripts / ("build.sh" if standalone else "install.sh")
        result = subprocess.run([script], cwd=self.root, env=env, capture_output=True,
                                text=True, timeout=30, umask=0o022)
        if failure:
            self.assertNotEqual(result.returncode, 0, result.stdout)
        else:
            self.assertEqual(result.returncode, 0, result.stderr)
        if not standalone and self.stage.exists():
            stage = Path(self.stage.read_text())
            self.assertEqual(stage.parent, self.target.resolve())
            self.assertFalse(stage.exists(), stage)
        if not standalone and not failure:
            self.assertEqual(self.binary.read_bytes(), b"new build")
            self.assertEqual(stat.S_IMODE(self.binary.stat().st_mode), 0o755)
            self.assertEqual(self.verified.read_text().splitlines(), [identity(self.binary)] * 2)
            tip = result.stdout.split("First check compatibility with: ")[1]
            self.assertEqual(shlex.split(tip), [str(self.binary), "trial", "15"])
        return result

    def test_fresh_private_builds(self):
        shared = self.root / "shared"
        shared.mkdir()
        shared.chmod(0o777)
        alias = self.root / "alias"
        alias.symlink_to(shared)
        # Model an inaccessible directory without needing another account or sudo.
        inaccessible = self.root / "inaccessible"
        inaccessible.mkdir()
        (inaccessible / "input-guard").write_bytes(b"unrelated")
        inaccessible.chmod(0)
        self.addCleanup(inaccessible.chmod, 0o700)
        default = self.root / ".build"
        default.mkdir()
        for directory in (default, shared):
            (directory / "input-guard").write_bytes(b"unrelated")
        stages = set()
        for build in (None, shared, alias, inaccessible):
            with self.subTest(build=build):
                self.run_script(build)
                self.assertNotIn(self.stage.read_text(), stages)
                stages.add(self.stage.read_text())
        inaccessible.chmod(0o700)
        for directory in (default, shared, inaccessible):
            self.assertEqual((directory / "input-guard").read_bytes(), b"unrelated")
            self.assertFalse((directory / "module-cache").exists())

    def test_aliases_and_nested_paths(self):
        self.target.mkdir()
        original = self.target
        alias = self.root / "alias"
        alias.symlink_to(original)
        for target in (alias, original / "missing/.."):
            self.target = target
            self.binary = target / "input-guard"
            self.run_script(original)
        self.run_script(self.binary)
        linked = self.root / "linked"
        linked.mkdir()
        previous = linked / "input-guard"
        self.binary.write_bytes(b"previous")
        os.link(self.binary, previous)
        self.run_script(linked)
        self.assertFalse(previous.samefile(self.binary))
        self.assertEqual(previous.read_bytes(), b"previous")
        nested = self.root / "out"
        self.target = nested / "input-guard"
        self.binary = self.target / "input-guard"
        self.run_script(nested)

    def test_failure_keeps_previous_install_and_cleans_only_own_stage(self):
        self.target.mkdir()
        self.binary.write_bytes(b"previous")
        original = identity(self.binary)
        other = self.target / ".input-guard.other"
        other.mkdir()
        for failure, status, count in (("compile", 42, 0), ("build verify", 43, 1),
                                       ("final verify", 43, 2), ("move", 44, 2)):
            with self.subTest(failure=failure):
                result = self.run_script(self.target, failure=failure)
                self.assertEqual(result.returncode, status, result.stderr)
                records = self.verified.read_text().splitlines() if self.verified.exists() else []
                self.assertEqual(len(records), count)
                self.assertEqual(self.binary.read_bytes(), b"previous")
                self.assertEqual(identity(self.binary), original)
                self.assertEqual(set(self.target.iterdir()), {self.binary, other})

    def test_directory_target(self):
        late = self.run_script(failure="late directory")
        self.assertIn("Refusing to install over a directory", late.stderr)
        early = self.run_script(failure="existing directory")
        self.assertIn("Refusing to install over a directory", early.stderr)
        self.assertFalse(self.stage.exists())
        self.assertEqual(list(self.binary.iterdir()), [])

    def test_standalone_custom_output(self):
        build = self.root / "standalone output"
        self.run_script(build, standalone=True)
        self.assertEqual((build / "input-guard").read_bytes(), b"new build")
        self.assertTrue((build / "module-cache/module").is_file())
        self.assertFalse(self.target.exists())


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] in ("swiftc", "codesign"):
        fixture_tool(sys.argv[1], sys.argv[2:])
    else:
        unittest.main()
