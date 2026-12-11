"""Installations that find each other (experiments/peers_device.py, TODO T53): how what the apps wrote is read as a
verdict, and what is read from launchd's log, from dns-sd and from the Mac's local-network decisions.

Nothing here runs the Mac's tools or boots a device: every function tested reads text or data it is given.
"""
import pathlib
import plistlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "experiments"))
import peers_device


def app(name, ways, **marks):
    """An app's file as Peers.swift writes it: marks are {way: {field: [peer, …]}}."""
    mechanisms = {}
    for way in ways:
        fields = marks.get(way, {})
        mechanisms[way] = {field: {peer: {"t": 1.5, "line": f"x from {peer} via {way}"} for peer in peers} for field, peers in fields.items()}
        mechanisms[way]["events"] = [{"t": 0.1, "what": f"{name} began {way}"}]
    return {"name": name, "asked": list(ways), "mechanisms": mechanisms}


def through(peer, way):
    found = {} if way == "socket" else {"found": [peer]}
    connected = [f"127.0.0.1:{peers_device.PORTS[peer]}"] if way == "socket" else [peer]
    return {**found, "connected": connected, "received": [peer], "replies": [peer]}


class Arguments(unittest.TestCase):
    def test_each_installation_listens_on_its_port_and_connects_to_the_others(self):
        self.assertEqual(peers_device.arguments("A", ["A", "B"]), ["-name", "A", "-listen", "5871", "-connect", "5872"])
        self.assertEqual(peers_device.arguments("Mac", ["A", "Mac"]), ["-name", "Mac", "-listen", "5879", "-connect", "5871"])
        # Three installations in the shared device, one for each device an agent names.
        self.assertEqual(peers_device.arguments("C", list(peers_device.SHARED_DEVICES)), ["-name", "C", "-listen", "5873", "-connect", "5871,5872"])
        self.assertEqual(len(set(peers_device.PORTS.values())), len(peers_device.PORTS))


class Verdicts(unittest.TestCase):
    def test_a_way_is_through_when_a_line_went_each_way(self):
        states = {"A": app("A", ["bonjour", "socket"], bonjour=through("B", "bonjour"), socket=through("B", "socket")),
                  "B": app("B", ["bonjour", "socket"], bonjour=through("A", "bonjour"), socket=through("A", "socket"))}
        table = peers_device.verdicts(states, ["A", "B"], ["bonjour", "socket"])
        self.assertTrue(table["bonjour"]["lineEachWay"] and table["bonjour"]["answered"])
        self.assertTrue(table["socket"]["pairs"]["A of B"]["connected"])
        self.assertIsNone(table["socket"]["pairs"]["A of B"]["found"], "sockets find nothing")
        self.assertEqual(table["bonjour"]["pairs"]["B of A"]["seconds"], 1.5)
        self.assertTrue(peers_device.through(states, ["A", "B"], ["bonjour", "socket"]))

    def test_one_way_only_is_not_through(self):
        states = {"A": app("A", ["multipeer"], multipeer={"found": ["B"], "received": ["B"]}),
                  "B": app("B", ["multipeer"], multipeer={"found": ["A"]})}
        entry = peers_device.verdicts(states, ["A", "B"], ["multipeer"])["multipeer"]
        self.assertFalse(entry["lineEachWay"])
        self.assertTrue(entry["pairs"]["A of B"]["received"] and not entry["pairs"]["B of A"]["received"])
        self.assertEqual(entry["lastSaid"]["B"], ["B began multipeer"])
        self.assertFalse(peers_device.through(states, ["A", "B"], ["multipeer"]))

    def test_a_way_not_asked_of_everyone_does_not_count_and_nothing_asked_is_not_through(self):
        states = {"A": app("A", ["socket", "netservice"], socket=through("B", "socket")), "B": app("B", ["socket"], socket=through("A", "socket"))}
        table = peers_device.verdicts(states, ["A", "B"], ["socket", "netservice"])
        self.assertFalse(table["netservice"]["asked"])
        self.assertTrue(peers_device.through(states, ["A", "B"], ["socket", "netservice"]))
        self.assertFalse(peers_device.through({"A": None, "B": None}, ["A", "B"], ["socket"]))

    def test_three_peers_need_every_pair(self):
        states = {"A": app("A", ["bonjour"], bonjour={"received": ["B", "Mac"], "replies": ["B", "Mac"]}),
                  "B": app("B", ["bonjour"], bonjour={"received": ["A", "Mac"], "replies": ["A", "Mac"]}),
                  "Mac": app("Mac", ["bonjour"], bonjour={"received": ["A"], "replies": ["A"]})}
        self.assertFalse(peers_device.through(states, ["A", "B", "Mac"], ["bonjour"]))
        states["Mac"] = app("Mac", ["bonjour"], bonjour={"received": ["A", "B"], "replies": ["A", "B"]})
        self.assertTrue(peers_device.through(states, ["A", "B", "Mac"], ["bonjour"]))


class Expected(unittest.TestCase):
    def test_the_type_the_list_leaves_out_is_to_be_refused_in_the_plain_app_alone(self):
        self.assertNotIn("bonjour-unlisted", peers_device.expected_ways("plain"))
        self.assertEqual(peers_device.expected_ways("bare"), peers_device.WAYS)
        noauth = {"mechanisms": {"bonjour-unlisted": {"events": [{"what": "listener ready on port 51000"},
                                                                 {"what": "listener failed(-65555: NoAuth)"}]}}}
        self.assertTrue(peers_device.refused({"A": noauth, "B": noauth}, ["A", "B"]))
        self.assertFalse(peers_device.refused({"A": noauth, "B": {"mechanisms": {}}}, ["A", "B"]))


class Reading(unittest.TestCase):
    def test_failed_lookups_are_counted_by_who_asked(self):
        text = ("2026-12-08 23:30:01.1 (user/501) <Warning>: failed lookup: name = com.apple.nehelper, requestor = Nearby[123], error = 3: No such process\n"
                "2026-12-08 23:30:01.2 (user/501) <Warning>: failed lookup: name = com.apple.nehelper, requestor = Nearby[123], error = 3: No such process\n"
                "2026-12-08 23:30:01.3 (user/501) <Warning>: failed lookup: name = com.apple.timed.xpc, requestor = locationd[9], error = 3: No such process\n")
        self.assertEqual(peers_device.failed_lookups(text), {"Nearby": {"com.apple.nehelper": 2}, "locationd": {"com.apple.timed.xpc": 1}})

    def test_spawned_says_what_launchd_started_and_why_once(self):
        text = ("2026-12-08 (user/501/com.apple.backboardd [1]) <Notice>: Successfully spawned backboardd[1] because speculative\n"
                "2026-12-08 (user/501/x [2]) <Notice>: Successfully spawned Nearby[2] because launch job demand\n"
                "2026-12-08 (user/501/x [3]) <Notice>: Successfully spawned Nearby[3] because launch job demand\n")
        self.assertEqual(peers_device.spawned(text), ["backboardd because speculative", "Nearby because launch job demand"])

    def test_dns_sd_browse_lines_are_read_with_interface_names(self):
        text = ("Browsing for _nearbylab._tcp.local.\n"
                "DATE: ---Tue 08 Dec 2026---\n"
                "23:30:00.123  ...STARTING...\n"
                "Timestamp     A/R    Flags  if Domain               Service Type         Instance Name\n"
                "23:30:00.200  Add        3   1 local.               _nearbylab._tcp.     A\n"
                "23:30:00.201  Add        3  14 local.               _nearbylab._tcp.     B side\n"
                "23:30:00.202  Add        2   1 local.               _nearbylab._tcp.     A\n"
                "23:30:00.300  Rmv        0   1 local.               _nearbylab._tcp.     A\n")
        self.assertEqual(peers_device.browsed(text, {1: "lo0", 14: "en0"}),
                         [dict(instance="A", interface="lo0"), dict(instance="B side", interface="en0")])

    def test_local_network_rules_are_read_from_the_keyed_archive(self):
        objects = ["$null", {"SigningIdentifier": plistlib.UID(2), "MulticastPreferenceSet": True, "DenyMulticast": False}, "dev.scratch.simulacrum.nearby",
                   {"SigningIdentifier": plistlib.UID(4), "MulticastPreferenceSet": False, "DenyMulticast": True}, "org.example.other"]
        data = plistlib.dumps({"$archiver": "NSKeyedArchiver", "$objects": objects, "$top": {}}, fmt=plistlib.FMT_BINARY)
        self.assertEqual(peers_device.rules(data, "dev.scratch.simulacrum.nearby"),
                         [dict(identifier="dev.scratch.simulacrum.nearby", asked=True, denied=False)])
        self.assertIsNone(peers_device.rules(b"not a plist", "x"))


if __name__ == "__main__":
    unittest.main()
