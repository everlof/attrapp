"""The landing page, the README's tables and its charts are made from measurements/ (site/build.py), and
measurements/ from the runs in evidence/ (site/collect.py). These fail when one lags behind the other."""
import importlib.util
import json
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def module(name):
    spec = importlib.util.spec_from_file_location(f"site_{name}", ROOT / "site" / f"{name}.py")
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


class SiteTests(unittest.TestCase):
    def test_the_page_and_the_readme_are_made_from_the_measurements(self):
        build = module("build")
        stale = [str(path.relative_to(ROOT)) for path, text in build.outputs(build.load()).items()
                 if not path.exists() or path.read_text() != text]
        self.assertEqual(stale, [], "these lag behind measurements/: run python3 site/build.py")

    @unittest.skipUnless((ROOT / "evidence").is_dir() and (ROOT / "site" / "collect.py").exists(),
                         "the runs are only on the Mac that made them")
    def test_the_measurements_have_the_newest_runs(self):
        collect = module("collect")
        have = json.loads((ROOT / "measurements" / "landing.json").read_text()).get("chosen", {})
        self.assertEqual(have, collect.selection(),
                         "evidence/ has newer runs than measurements/: run python3 site/collect.py, then python3 site/build.py")


if __name__ == "__main__":
    unittest.main()
