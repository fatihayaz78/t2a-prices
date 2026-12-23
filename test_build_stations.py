#!/usr/bin/env python3
"""Checks for the station list builder; no network."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

import build_stations as b

CC_BY = {"Title": "Open Charge Map Contributors",
         "License": "Licensed under Creative Commons Attribution 4.0 International (CC BY 4.0)"}
CC0 = {"Title": "Otopriz", "License": "CC-0"}
NC = {"Title": "Oplaadpalen.nl", "License": "Licensed under Attribution-NonCommercial-ShareAlike "
      "3.0 : http://creativecommons.org/licenses/by-nc-sa/3.0/"}


def poi(i, provider=CC_BY, **kw):
    return {"ID": i, "DataProvider": provider,
            "AddressInfo": {"Title": f"S{i}", "Latitude": 41.0, "Longitude": 29.0}, **kw}


class Records(unittest.TestCase):
    def test_only_free_licences_are_republished(self):
        self.assertTrue(b.may_republish(poi(1)))
        self.assertTrue(b.may_republish(poi(1, CC0)))
        self.assertTrue(b.may_republish(poi(1, {"License": "Licensed under CC0  by data sharing agreement"})))
        self.assertFalse(b.may_republish(poi(1, NC)))
        self.assertFalse(b.may_republish(poi(1, {"License": "CC BY-NC 4.0"})))
        self.assertFalse(b.may_republish(poi(1, {"License": None})))
        self.assertFalse(b.may_republish(poi(1, None)))

    def test_unusable_records_are_left_out(self):
        bad = [poi(1, AddressInfo={"Title": "x", "Latitude": 0, "Longitude": 0}),
               poi(2, AddressInfo={"Title": "Test cihazı", "Latitude": 41, "Longitude": 29}),
               poi(3, StatusType={"Title": "Removed (Decommissioned)"}), poi(4, NC)]
        self.assertEqual([s["ID"] for s in b.build(bad + [poi(6), poi(5)], {}, "TR")], [5, 6])

    def test_corrections(self):
        ov = {"remove": [1], "patch": {"2": {"title": "New"}},
              "add": [{"id": 900000001, "title": "Own", "lat": 40, "lng": 30},
                      {"id": 900000002, "title": "Thai", "lat": 13, "lng": 100, "country": "TH"}]}
        got = b.build([poi(1), poi(2)], ov, "TR")
        self.assertEqual([(s["ID"], s["AddressInfo"]["Title"]) for s in got],
                         [(2, "New"), (900000001, "Own")])


class Publishing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.ov = os.path.join(self.dir, "ov.json")
        with open(self.ov, "w") as f:
            f.write("{}")
        self.stations = os.path.join(self.dir, "stations")

    def run_with(self, answer, key="secret", out=None):
        fetch = mock.Mock(side_effect=answer if isinstance(answer, Exception) else None,
                          return_value=answer)
        text = io.StringIO()
        with mock.patch.multiple(b, PUBLISHED=self.stations, OVERRIDES=self.ov, fetch=fetch), \
                mock.patch.dict(os.environ, {"OCM_API_KEY": key, "STATION_COUNTRIES": "TR"}), \
                mock.patch.object(sys, "argv", ["x", "--out", out or self.stations]), \
                contextlib.redirect_stdout(text):
            b.main()
        return text.getvalue()

    def read(self, name, folder=None):
        with open(os.path.join(folder or self.stations, name), encoding="utf-8") as f:
            return json.load(f)

    def age(self):
        """Pretend that the published list is from an earlier day."""
        day = self.read("index.json")["countries"][0]["checked"]
        for name in ("index.json", "stations_tr.json"):
            path = os.path.join(self.stations, name)
            with open(path) as f:
                text = f.read()
            with open(path, "w") as f:
                f.write(text.replace(day, "2026-01-01T00:00:00Z"))

    def test_unchanged_list_only_gets_a_new_check_date(self):
        self.run_with([poi(i) for i in range(10)])
        self.age()
        self.assertIn("unchanged", self.run_with([poi(i) for i in range(10)]))
        entry = self.read("index.json")["countries"][0]
        self.assertEqual(entry["generated"], "2026-01-01T00:00:00Z")
        self.assertEqual(self.read("stations_tr.json")["generated"], entry["generated"])
        self.assertGreater(entry["checked"], entry["generated"])

    def test_changed_list_is_published(self):
        self.run_with([poi(i) for i in range(10)])
        self.age()
        self.run_with([poi(i) for i in range(11)])
        entry, data = self.read("index.json")["countries"][0], self.read("stations_tr.json")
        self.assertEqual((entry["count"], data["count"], len(data["stations"])), (11, 11, 11))
        self.assertEqual(entry["generated"], entry["checked"])

    def test_bad_answers_keep_the_published_list(self):
        self.run_with([poi(i) for i in range(10)])
        before = self.read("index.json"), self.read("stations_tr.json")
        error = urllib.error.HTTPError("https://x/?key=secret", 403, "no", {}, None)
        for answer in ([], {"error": 1}, [poi(i) for i in range(7)], [poi(i, NC) for i in range(10)],
                       error, urllib.error.URLError("key=secret")):
            out = self.run_with(answer)
            self.assertIn("kept the previous list", out)
            self.assertNotIn("secret", out)
            self.assertEqual((self.read("index.json"), self.read("stations_tr.json")), before)
        self.assertIn("not set", self.run_with([], key=""))

    def test_the_app_build_keeps_other_sources(self):
        self.run_with([poi(i) for i in range(10)])
        out = os.path.join(self.dir, "assets")
        os.makedirs(out)
        osm = {"code": "TH", "file": "stations_th_osm.json", "source": "osm"}
        with open(os.path.join(out, "index.json"), "w") as f:
            json.dump({"countries": [{"code": "TR", "file": "stations_tr.json", "source": "ocm"}, osm]}, f)
        for key in ("secret", ""):  # without a key the published list is used
            self.run_with([poi(i) for i in range(10)], key=key, out=out)
            index = self.read("index.json", out)["countries"]
            self.assertEqual([c["file"] for c in index], ["stations_tr.json", "stations_th_osm.json"])
            self.assertEqual(self.read("stations_tr.json", out)["count"], 10)


if __name__ == "__main__":
    unittest.main()
