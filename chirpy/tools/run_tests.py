"""Runs Chirpy's own tests: copies app/ and tests/test_app.py into a fresh temporary folder and runs pytest there.

    python tools/run_tests.py            (use the runtime's python.exe, with pytest installed in it)

The tests use fakes: no microphone, no speech model, no keys pressed, no paste, no registry, no window on screen. Every file the
app writes during them stays in the temporary folder, which is removed at the end.
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent  # the chirpy folder


def main():
    with tempfile.TemporaryDirectory(prefix="chirpy-tests-") as tmp:
        tmp_path = Path(tmp)
        inside = tmp_path / "app"
        shutil.copytree(HERE / "app", inside, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(HERE / "installer", tmp_path / "installer")
        shutil.copytree(HERE / "tools", tmp_path / "tools", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(HERE / "LICENSE", tmp_path / "LICENSE")
        shutil.copy(HERE / "THIRD-PARTY-NOTICES.md", tmp_path / "THIRD-PARTY-NOTICES.md")
        shutil.copy(HERE / "tests" / "test_app.py", inside / "test_light_inside.py")
        shutil.copy(HERE / "tests" / "test_repairs.py", tmp_path / "test_repairs_inside.py")
        base_args = [sys.executable, "-s", "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider",
                     "--basetemp", str(tmp_path / "t")]
        try:
            run_app = subprocess.run(base_args + ["test_light_inside.py"], cwd=inside)
            if run_app.returncode != 0:
                return run_app.returncode
        finally:
            (inside / "test_light_inside.py").unlink(missing_ok=True)
        run_repairs = subprocess.run(base_args + [str(tmp_path / "test_repairs_inside.py")], cwd=tmp_path)
        return run_repairs.returncode


if __name__ == "__main__":
    sys.exit(main())
