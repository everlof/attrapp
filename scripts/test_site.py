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

    @unittest.skipUnless((ROOT / "site" / "collect.py").exists(), "the collector is only in the lab's own copy")
    def test_another_device_s_helpers_are_not_counted(self):
        # A weighing of 8 December: the shared device's four helpers and launchd_sim, and the four of a device that
        # another session booted meanwhile, which has its own launchd_sim elsewhere (TODO T57).
        weighed = {"SimRenderServer 95206": 94.7, "SimMetalHost 95207": 7.3, "SimMetalHost 95208": 7.3, "SimMetalHost 95209": 39.2,
                   "launchd_sim 95210": 5.3, "SimRenderServer 96541": 93.0, "SimMetalHost 96545": 7.3, "SimMetalHost 96548": 7.3,
                   "SimMetalHost 96550": 15.9}
        kept = dict(module("collect").own_helpers(weighed))
        self.assertEqual(sorted(kept), ["SimMetalHost 95207", "SimMetalHost 95208", "SimMetalHost 95209", "SimRenderServer 95206", "launchd_sim 95210"])
        self.assertEqual(dict(module("collect").own_helpers({"SimRenderServer 1": 9.0, "SimMetalHost 2": 7.0})), {"SimRenderServer 1": 9.0, "SimMetalHost 2": 7.0})

    @unittest.skipUnless((ROOT / "evidence").is_dir() and (ROOT / "site" / "collect.py").exists(),
                         "the runs are only on the Mac that made them")
    def test_the_measurements_have_the_newest_runs(self):
        collect = module("collect")
        have = json.loads((ROOT / "measurements" / "landing.json").read_text()).get("chosen", {})
        self.assertEqual(have, collect.selection(),
                         "evidence/ has newer runs than measurements/: run python3 site/collect.py, then python3 site/build.py")


if __name__ == "__main__":
    unittest.main()
