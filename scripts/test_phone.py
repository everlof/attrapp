"""A real phone as the camera, microphone, motion and position of a device's apps (experiments/phone_device.py, TODO
T54): what its page's samples become for the motion library, its sound at the library's rate, the feed the libraries
read, the key, and the files it changes in the device.

Nothing here runs a Mac tool: the feed and the host listen on 127.0.0.1 on a port the system chooses, the place is
given no device, and the device's files are written into a temporary folder.
"""
import array
import json
import math
import pathlib
import socket
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "experiments"))
import motion_device
import phone_device

G = phone_device.G


def samples(data):
    found = array.array("f")
    found.frombytes(data)
    if sys.byteorder != "little":
        found.byteswap()
    return list(found)


def floats(values):
    made = array.array("f", values)
    if sys.byteorder != "little":
        made.byteswap()
    return made.tobytes()


def close(seen, wanted, within=1e-3):
    return seen is not None and len(seen) == len(wanted) and all(abs(a - b) <= within for a, b in zip(seen, wanted))


class Attitude(unittest.TestCase):
    def test_gravity_is_the_motion_librarys_for_its_pitch_and_roll(self):
        for pitch, roll, yaw in ((0, 0, 0), (60, 0, 0), (0, -45, 30), (30, 20, -90), (-70, 80, 170)):
            q = phone_device.attitude(math.radians(pitch), math.radians(roll), math.radians(yaw))
            self.assertTrue(close(phone_device.into_phone(q, (0, 0, -1)), motion_device.gravity_of(pitch, roll)), (pitch, roll, yaw))

    def test_triple_takes_three_numbers_only(self):
        self.assertEqual(phone_device.triple([1, 2.5, -3]), [1.0, 2.5, -3.0])
        for wrong in (None, [1, 2], [1, 2, None], "1,2,3", [1, 2, 3, 4]):
            self.assertIsNone(phone_device.triple(wrong))


class Motion(unittest.TestCase):
    def test_a_phone_lying_face_up_with_its_top_to_the_north(self):
        found = phone_device.Motion().sample(dict(t=0, o=[0, 0, 0], h=0, g=[0, 0, -G], a=[0, 0, 0]), ios=True)
        self.assertEqual(found["attitude"], [0.0, 0.0, -90.0])
        self.assertTrue(close(found["acceleration"], [0, 0, -1]))
        self.assertTrue(close(found["user"], [0, 0, 0]))
        self.assertEqual(found["rotation"], [0.0, 0.0, 0.0])

    def test_the_compass_gives_north_where_alpha_starts_anywhere(self):
        found = phone_device.Motion().sample(dict(t=0, o=[123, 0, 0], h=90), ios=True)
        self.assertEqual(found["attitude"][2], 180.0)               # facing east: alpha 270, yaw 180

    def test_held_up_its_pitch_is_beta_and_the_accelerometer_reads_gravity(self):
        pitch = math.radians(60)
        found = phone_device.Motion().sample(dict(t=0, o=[0, 60, 0], g=[0, -G * math.sin(pitch), -G * math.cos(pitch)]), ios=True)
        self.assertEqual(found["attitude"][:2], [60.0, 0.0])
        self.assertTrue(close(found["acceleration"], [0, -math.sin(pitch), -math.cos(pitch)]))
        self.assertTrue(close(found["user"], [0, 0, 0]))

    def test_the_w3cs_sign_is_turned_into_coremotions(self):
        motion = phone_device.Motion()
        for index in range(5):
            found = motion.sample(dict(t=index * 16, o=[0, 0, 0], g=[0, 0, G]))
            self.assertTrue(close(found["acceleration"], [0, 0, -1]), found)

    def test_a_browser_that_gives_coremotions_sign_is_found_out_from_its_samples(self):
        motion = phone_device.Motion()
        first = motion.sample(dict(t=0, o=[0, 0, 0], g=[0, 0, -G]))
        self.assertTrue(close(first["acceleration"], [0, 0, 1]))       # not iOS: the W3C's sign at first
        for index in range(1, 4):
            later = motion.sample(dict(t=index * 16, o=[0, 0, 0], g=[0, 0, -G]))
        self.assertTrue(close(later["acceleration"], [0, 0, -1]))

    def test_turning_left_at_90_degrees_a_second_is_pi_over_2_about_z(self):
        motion = phone_device.Motion()
        for index in range(30):
            t = index / 60
            found = motion.sample(dict(t=t * 1000, o=[0, 0, 0], h=(360 - 90 * t) % 360), ios=True)
        self.assertTrue(close(found["rotation"], [0, 0, math.pi / 2], 1e-3), found)

    def test_a_pause_of_half_a_second_starts_the_rate_again(self):
        motion = phone_device.Motion()
        motion.sample(dict(t=0, o=[0, 0, 0], h=0), ios=True)
        motion.sample(dict(t=100, o=[0, 0, 0], h=350), ios=True)
        self.assertNotEqual(motion.rotation, [0.0, 0.0, 0.0])
        found = motion.sample(dict(t=700, o=[0, 0, 0], h=300), ios=True)
        self.assertEqual(found["rotation"], [0.0, 0.0, 0.0])

    def test_without_an_orientation_the_accelerometer_alone(self):
        found = phone_device.Motion().sample(dict(t=0, g=[0, 0, -G]), ios=True)
        self.assertEqual(set(found), {"acceleration"})

    def test_a_sample_that_says_nothing_is_none(self):
        self.assertIsNone(phone_device.Motion().sample(dict(t=0, o=None, g="no")))


class Sound(unittest.TestCase):
    def test_at_48_khz_it_is_passed_on_as_it_is(self):
        given = floats([0.0, 0.25, -0.5, 1.0])
        self.assertEqual(phone_device.Sound().resample(given, 48000), given)

    def test_a_second_at_44_1_khz_is_a_second_at_48_khz_in_any_pieces(self):
        tone = [0.5 * math.sin(2 * math.pi * 1000 * index / 44100) for index in range(44100)]
        whole = samples(phone_device.Sound().resample(floats(tone), 44100))
        sound, pieces = phone_device.Sound(), []
        for start in range(0, 44100, 4410):
            pieces += samples(sound.resample(floats(tone[start:start + 4410]), 44100))
        self.assertLessEqual(abs(len(whole) - 48000), 1)
        self.assertEqual(len(pieces), len(whole))
        self.assertTrue(close(pieces, whole, 1e-6))
        # A sample is made from the one before it, so the sound comes a sample of the phone's late: 23 µs.
        late = [0.5 * math.sin(2 * math.pi * 1000 * (index / 48000 - 1 / 44100)) for index in range(2, 200)]
        self.assertTrue(close(whole[2:200], late, 0.01))

    def test_half_a_sample_and_nothing_make_nothing(self):
        self.assertEqual(phone_device.Sound().resample(b"\x00\x00", 44100), b"")
        self.assertEqual(phone_device.Sound().resample(b"", 44100), b"")


class Feed(unittest.TestCase):
    def setUp(self):
        mock.patch.object(phone_device, "say").start()
        self.addCleanup(mock.patch.stopall)
        self.feed = phone_device.Feed(0)
        self.addCleanup(self.feed.close)
        self.port = self.feed.listener.getsockname()[1]

    def client(self, hello):
        link = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        self.addCleanup(link.close)
        link.sendall(hello + b"\n")
        return link

    def until(self, test):
        end = time.time() + 5
        while time.time() < end and not test():
            time.sleep(0.02)
        return test()

    def test_a_client_is_sent_what_it_asked_for_and_nothing_else(self):
        link = self.client(json.dumps(dict(want="audio", app="dev.example.ears")).encode())
        self.assertTrue(self.until(lambda: self.feed.taking()["audio"] == ["dev.example.ears"]))
        self.assertEqual(self.feed.give("motion", b"{}\n"), 0)
        self.assertEqual(self.feed.give("audio", b"abcd"), 1)
        self.assertEqual(link.recv(16), b"abcd")

    def test_a_client_that_asks_for_nothing_known_is_let_go(self):
        link = self.client(b'{"want": "video"}')
        self.assertEqual(link.recv(16), b"")
        self.assertEqual(self.feed.taking(), dict(audio=[], motion=[]))

    def test_closing_lets_every_client_go(self):
        link = self.client(b'{"want": "motion"}')
        self.assertTrue(self.until(lambda: self.feed.taking()["motion"]))
        self.feed.close()
        self.assertEqual(link.recv(16), b"")


class Key(unittest.TestCase):
    def page(self, given):
        page = phone_device.Page.__new__(phone_device.Page)
        page.headers = {"X-Attrapp-Key": given} if given is not None else {}
        page.server = mock.Mock()
        page.server.host.key = "the-key"
        page.answer = mock.Mock()
        return page

    def test_only_the_printed_key_is_let_in(self):
        self.assertTrue(self.page("the-key").allowed())
        for wrong in ("not-the-key", "", None):
            page = self.page(wrong)
            self.assertFalse(page.allowed())
            self.assertEqual(page.answer.call_args[0][0], 403)


class Host(unittest.TestCase):
    def setUp(self):
        mock.patch.object(phone_device, "say").start()
        self.addCleanup(mock.patch.stopall)
        self.host = phone_device.Host(None, "no device", "key", 0, 1)
        self.addCleanup(self.host.feed.close)

    def test_a_picture_is_a_jpeg(self):
        with self.assertRaises(ValueError):
            self.host.picture(b"\x89PNG", "back")

    def test_a_position_off_the_earth_is_refused_and_one_on_it_kept(self):
        with self.assertRaises(ValueError):
            self.host.located(dict(lat=91, lon=0))
        self.host.located(dict(lat=59.3326, lon=18.0649))
        end = time.time() + 5
        while time.time() < end and not self.host.place.given:
            time.sleep(0.02)
        self.assertEqual(self.host.status()["located"]["latitude"], 59.3326)
        self.assertNotIn("exit", self.host.status()["located"])    # with no device, nothing is handed on

    def test_a_rate_no_microphone_has_is_refused(self):
        with self.assertRaises(ValueError):
            self.host.audio(floats([0.0]), 4000)


class Files(unittest.TestCase):
    def test_put_writes_in_one_move_and_takes_only_its_own_file_away(self):
        with tempfile.TemporaryDirectory() as folder:
            home = pathlib.Path(folder) / "audio"
            phone_device.put(home, "hear.json", dict(hear=dict(kind="live", port=5890)))
            (home / "heard-1.wav").write_bytes(b"RIFF")
            self.assertEqual(json.loads((home / "hear.json").read_text()), dict(hear=dict(kind="live", port=5890)))
            phone_device.put(home, "hear.json", None)
            self.assertEqual(sorted(path.name for path in home.iterdir()), ["heard-1.wav"])


class TakeBack(unittest.TestCase):
    """What `serve` wrote into the device's sound and motion, taken back when it stops."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.hear, self.motion = pathlib.Path(folder.name) / "audio", pathlib.Path(folder.name) / "motion"

    def serve(self, heard_before, moved_before):
        if heard_before:
            phone_device.put(self.hear, "hear.json", dict(hear=heard_before))
        if moved_before:
            phone_device.put(self.motion, "motion.json", moved_before)
        phone_device.put(self.hear, "hear.json", dict(hear=dict(kind="live", port=5890)))
        phone_device.put(self.motion, "motion.json", {**(moved_before or {}), "live": dict(port=5890)})

    def held(self):
        return phone_device.audio_device.held(self.hear), phone_device.motion_device.held(self.motion)

    def test_a_device_with_nothing_set_has_nothing_set_again(self):
        self.serve(None, None)
        self.assertEqual(phone_device.take_back(self.hear, self.motion, None, 5890), dict(audio=False, motion=False))
        self.assertEqual(self.held(), (None, None))

    def test_what_was_set_before_comes_back(self):
        tone, walk = dict(kind="tone", frequency=440, level=-12), dict(gait=dict(kind="walk"), at=1.0)
        self.serve(tone, walk)
        self.assertEqual(phone_device.take_back(self.hear, self.motion, tone, 5890), dict(audio=True, motion=True))
        self.assertEqual(self.held(), (tone, walk))

    def test_what_was_set_meanwhile_stays(self):
        self.serve(None, None)
        noise = dict(kind="noise", level=-20)
        phone_device.put(self.hear, "hear.json", dict(hear=noise))         # `attrapp audio` while the phone serves
        run = dict(gait=dict(kind="run"), at=2.0, live=dict(port=5890))       # `attrapp motion` keeps the phone's entry
        phone_device.put(self.motion, "motion.json", run)
        phone_device.take_back(self.hear, self.motion, None, 5890)
        self.assertEqual(self.held(), (noise, dict(gait=dict(kind="run"), at=2.0)))

    def test_another_serves_feed_is_left_alone(self):
        self.serve(None, None)
        self.assertEqual(phone_device.take_back(self.hear, self.motion, None, 5999), dict(audio=True, motion=True))


class Serve(unittest.TestCase):
    """`serve` changes the device only once nothing more can fail on the way: the device's tools are stand-ins."""

    def test_a_port_another_holds_changes_nothing_in_the_device(self):
        with tempfile.TemporaryDirectory() as folder:
            home = pathlib.Path(folder)
            patches = [
                mock.patch.object(phone_device.motion_device, "find", return_value=("U", "Shutdown")),
                mock.patch.object(phone_device.subprocess, "check_output", return_value=json.dumps(dict(devices={}))),
                mock.patch.object(phone_device, "certificate", return_value=("key.pem", "cert.pem")),
                mock.patch.object(phone_device.ssl, "SSLContext"),
                mock.patch.object(phone_device, "Host"),
                mock.patch.object(phone_device, "Server", side_effect=OSError(48, "Address already in use")),
                mock.patch.object(phone_device.xctest, "into_apps"),
                mock.patch.object(phone_device.camera_device, "start_newest"),
                mock.patch.object(phone_device.audio_device, "folder", return_value=home / "audio"),
                mock.patch.object(phone_device.motion_device, "folder", return_value=home / "motion"),
            ]
            for each in patches:
                each.start()
            self.addCleanup(mock.patch.stopall)
            with self.assertRaises(OSError):
                phone_device.serve("U", address_given="192.0.2.7")
            phone_device.xctest.into_apps.assert_not_called()
            phone_device.camera_device.start_newest.assert_not_called()
            phone_device.Host.return_value.feed.close.assert_called_once_with()
            self.assertEqual(list(home.iterdir()), [])


class Command(unittest.TestCase):
    def test_attrapp_phone_names_the_device_and_where_to_serve(self):
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
        import simulacrum
        given = simulacrum.arguments(["phone", "SIMULACRUM XCTEST EMPTY", "--port", "6000", "--address", "192.168.1.20"])
        self.assertEqual((given.operation, given.device, given.port, given.address), ("phone", "SIMULACRUM XCTEST EMPTY", 6000, "192.168.1.20"))
        self.assertEqual(simulacrum.arguments(["phone", "U"]).port, phone_device.PORT)

    def test_the_scripts_own_options(self):
        self.assertEqual(phone_device.options(["serve", "U", "--camera-log=/x/y.log", "--port=1"]), {"camera-log": "/x/y.log", "port": "1"})


if __name__ == "__main__":
    unittest.main()
