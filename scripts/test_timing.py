"""How long an agent's work takes in a light device and in a whole one (experiments/timing_device.py, TODO T61): the
order of the modes, how a device is prepared for each, and the medians. Nothing here runs a Mac tool."""
import pathlib
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "experiments"))
import timing_device


def done(mode, seconds, complete=True, slept=False, megabytes=500):
    steps = {name: dict(seconds=seconds / len(timing_device.STEPS), exit=0) for name in timing_device.STEPS}
    return dict(mode=mode, seconds=seconds, steps=steps, complete=complete, macSlept=slept, weight=dict(megabytesInTheDevice=megabytes))


class Order(unittest.TestCase):
    def test_each_mode_comes_first_once_in_three_rounds(self):
        rounds = [timing_device.order(timing_device.MODES, index) for index in range(3)]
        self.assertEqual(rounds, [["whole", "slim", "light"], ["slim", "light", "whole"], ["light", "whole", "slim"]])

    def test_one_mode_is_always_alone(self):
        self.assertEqual(timing_device.order(("light",), 4), ["light"])


class Prepare(unittest.TestCase):
    def setUp(self):
        self.light = mock.patch.object(timing_device, "light_device").start()
        self.boot_real = mock.patch.object(timing_device.xctest, "boot_real").start()
        self.addCleanup(mock.patch.stopall)
        self.light.apply.side_effect = lambda udid, level: dict(level=level)

    def test_whole_takes_the_level_away_and_turns_every_job_on(self):
        self.assertEqual(timing_device.prepare("U", "whole", "OUT"), dict(level="whole"))
        self.light.remove.assert_called_once_with("U")
        self.boot_real.assert_called_once_with("U", [], "OUT")
        self.light.apply.assert_not_called()

    def test_slim_and_light_are_attrapps_own_levels(self):
        self.assertEqual(timing_device.prepare("U", "slim", "OUT"), dict(level="slim"))
        self.assertEqual(timing_device.prepare("U", "light", "OUT"), dict(level="empty"))
        self.assertEqual(self.light.remove.call_count, 2)
        self.boot_real.assert_not_called()


class Medians(unittest.TestCase):
    def test_only_complete_runs_in_which_the_mac_was_awake_count(self):
        runs = [done("whole", 300), done("whole", 200), done("whole", 900, complete=False), done("whole", 100, slept=True),
                done("light", 90, megabytes=600), done("light", 110, megabytes=700)]
        found = timing_device.medians(runs)
        self.assertEqual(found["whole"]["runs"], 2)
        self.assertEqual(found["whole"]["seconds"], 250)
        self.assertEqual(found["light"]["seconds"], 100)
        self.assertEqual(found["light"]["megabytesInTheDevice"], 650)
        self.assertEqual(found["light"]["steps"]["boot"], round(100 / len(timing_device.STEPS), 2))

    def test_a_mode_with_no_complete_run_has_none(self):
        self.assertEqual(timing_device.medians([done("slim", 50, complete=False)]), {})


if __name__ == "__main__":
    unittest.main()
