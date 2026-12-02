"""Tests for the add-on server: caching, auth, write allowlist, summary shape."""
import http.client
import json
import os
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

os.environ["DASH_OPTIONS_FILE"] = "/nonexistent/options.json"
os.environ["TECHNITIUM_TOKEN"] = "test-token"
os.environ["DASH_API_KEY"] = "secret-key"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "technitium_dash", "app"))

import server  # noqa: E402

REAL_TCALL = server.tcall

NODES = {"status": "ok", "response": {"clusterInitialized": True, "clusterNodes": [
    {"name": "cyberdyne.dns.home.arpa", "type": "Primary", "state": "Self", "version": "15.6.1"},
    {"name": "umbrel.dns.home.arpa", "type": "Secondary", "state": "Connected", "version": "15.6.1"},
]}}


def stats(q, b, c):
    return {"status": "ok", "response": {"stats": {
        "totalQueries": q, "totalBlocked": b, "totalCached": c, "totalNxDomain": 1,
        "totalServerFailure": 0, "totalClients": 3, "blockListZones": 10,
        "allowedZones": 0, "blockedZones": 0}}}


class FakeTechnitium:
    def __init__(self):
        self.calls = []
        self.lock = threading.Lock()
        self.down = set()
        self.settings = {}  # overrides for the settings/get response
        self.apps = []

    def __call__(self, path, params=None, timeout=15):
        params = dict(params or {})
        with self.lock:
            self.calls.append((path, params))
        node = params.get("node", "")
        if node.split(".")[0] in self.down:
            return {"status": "error", "errorMessage": f"{node} unreachable"}
        if path == "admin/cluster/state":
            return NODES
        if path == "dashboard/stats/get":
            return {"cluster": stats(300, 30, 200), "cyberdyne.dns.home.arpa": stats(200, 20, 150),
                    "umbrel.dns.home.arpa": stats(100, 10, 50)}[node]
        if path == "dashboard/stats/getTop" and params.get("statsType") == "TopClients":
            return {"status": "ok", "response": {"topClients": [{"name": f"10.0.0.{i}", "hits": 1} for i in range(10)]}}
        if path == "settings/get":
            return {"status": "ok", "response": {"enableBlocking": True, "temporaryDisableBlockingTill": None,
                                                 "blockingType": "NxDomain", "blockListUrls": ["a"],
                                                 **self.settings}}
        if path == "apps/list":
            return {"status": "ok", "response": {"apps": self.apps}}
        return {"status": "ok", "response": {}}

    def count(self, path):
        return sum(1 for p, _ in self.calls if p == path)


class ServerTest(unittest.TestCase):
    def setUp(self):
        server.CACHE = server.TTLCache()
        server._settle_until = 0.0
        self.fake = FakeTechnitium()
        self.p = mock.patch.object(server, "tcall", self.fake)
        self.p.start()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.p.stop()

    def req(self, path, method="GET", body=None, key="secret-key", headers=None):
        h = dict(headers or {})
        if key:
            h["Authorization"] = f"Bearer {key}"
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        r = urllib.request.Request(self.base + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(r, timeout=10) as resp:
                return resp.status, json.loads(resp.read() or b"null")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"null")

    # --- auth
    def test_health_is_open(self):
        code, body = self.req("/api/health", key=None)
        self.assertEqual(code, 200)
        self.assertTrue(body["tokenConfigured"])
        self.assertFalse(body["urlConfigured"])  # the tests set no TECHNITIUM_URL
        with mock.patch.object(server, "BASE", "http://dns.example:5380"):
            self.assertTrue(self.req("/api/health", key=None)[1]["urlConfigured"])

    def test_no_url_is_an_error_not_a_guess(self):
        with mock.patch.object(server, "BASE", ""):
            r = REAL_TCALL("admin/cluster/state")
        self.assertEqual(r["status"], "error")
        self.assertIn("URL not configured", r["errorMessage"])

    def test_api_key_required(self):
        self.assertEqual(self.req("/api/summary", key=None)[0], 401)
        self.assertEqual(self.req("/api/summary", key="wrong")[0], 401)
        self.assertEqual(self.req("/api/summary")[0], 200)

    def test_ingress_proxy_trusted(self):
        with mock.patch.object(server, "INGRESS_PROXY", "127.0.0.1"):
            self.assertEqual(self.req("/api/nodes", key=None)[0], 200)

    # --- static
    def test_images_served_by_exact_name_only(self):
        h = {"Authorization": "Bearer secret-key"}
        with urllib.request.urlopen(urllib.request.Request(self.base + "/img/tab_overview.jpg", headers=h), timeout=10) as r:
            self.assertEqual(r.headers["Content-Type"], "image/jpeg")
            self.assertTrue(r.read().startswith(b"\xff\xd8"))
        for bad in ("/img/../server.py", "/img/%2e%2e/server.py", "/img/nope.jpg", "/img/"):
            self.assertEqual(self.req(bad)[0], 404, bad)
        self.assertEqual(self.req("/img/tab_overview.jpg", key=None)[0], 401)

    # --- caching
    def test_reads_are_cached(self):
        for _ in range(5):
            self.req("/tapi/dashboard/stats/get?node=cluster&type=LastHour")
        self.assertEqual(self.fake.count("dashboard/stats/get"), 1)

    def test_cluster_clients_are_distinct_count(self):
        # Technitium's own cluster totalClients undercounts; we count the full client list.
        code, body = self.req("/tapi/dashboard/stats/get?node=cluster&type=LastHour")
        self.assertEqual(body["response"]["stats"]["totalClients"], 10)
        top = [p for path, p in self.fake.calls if path == "dashboard/stats/getTop"]
        self.assertEqual(top[0]["limit"], "100000")
        code, body = self.req("/tapi/dashboard/stats/get?node=umbrel.dns.home.arpa&type=LastHour")
        self.assertEqual(self.fake.count("dashboard/stats/getTop"), 1)
        self.assertEqual(body["response"]["stats"]["totalQueries"], 100)
        self.assertEqual(server.get_summary()["cluster"]["totalClients"], 10)

    def test_cache_is_single_flight(self):
        def slow(path, params=None, timeout=15):
            time.sleep(0.2)
            return self.fake(path, params)
        with mock.patch.object(server, "tcall", slow):
            ts = [threading.Thread(target=self.req, args=("/tapi/apps/list?node=x",)) for _ in range(6)]
            [t.start() for t in ts]
            [t.join() for t in ts]
        self.assertEqual(self.fake.count("apps/list"), 1)

    def test_errors_cached_briefly(self):
        self.fake.down.add("umbrel")
        server.cached_tcall("dashboard/stats/get", {"node": "umbrel.dns.home.arpa"})
        hit = server.CACHE.peek(("t", "dashboard/stats/get", (("node", "umbrel.dns.home.arpa"),)))
        self.assertEqual(hit[2], server.ERROR_TTL)

    def age(self, key, seconds):
        """Make a cache entry look `seconds` older."""
        with server.CACHE._lock:
            t, v, ttl = server.CACHE._d[key]
            server.CACHE._d[key] = (t - seconds, v, ttl)

    def test_expired_entries_are_swept(self):
        for i in range(50):
            server.cached_tcall("logs/query", {"node": "a", "pageNumber": str(i)})
        server.CACHE.put("drift", {"ok": True}, server.DRIFT_TTL)
        self.assertEqual(len(server.CACHE._d), 51)
        for key in list(server.CACHE._d):
            self.age(key, 10 * server.DRIFT_TTL)
        server.CACHE._swept -= server.SWEEP_EVERY + 1
        server.cached_tcall("logs/query", {"node": "a", "pageNumber": "fresh"})
        fresh = ("t", "logs/query", (("node", "a"), ("pageNumber", "fresh")))
        # only the new entry is left, plus drift, which is served stale while it recomputes
        self.assertEqual(set(server.CACHE._d), {fresh, "drift"})
        self.assertEqual(set(server.CACHE._key_locks), {fresh})

    def test_sweep_is_throttled(self):
        server.cached_tcall("logs/query", {"node": "a", "pageNumber": "1"})
        self.age(("t", "logs/query", (("node", "a"), ("pageNumber", "1"))), 10 * server.CACHE_S)
        server.cached_tcall("logs/query", {"node": "a", "pageNumber": "2"})
        self.assertEqual(len(server.CACHE._d), 2)  # swept at most once per SWEEP_EVERY

    def test_query_logger_lookup_retried_after_a_failure(self):
        node = "umbrel.dns.home.arpa"
        self.fake.apps = [{"name": "Query Logs (Sqlite)", "dnsApps": [
            {"isQueryLogger": True, "classPath": "QueryLogsSqlite.App"}]}]
        self.fake.down.add("umbrel")
        code, body = self.req(f"/tapi/logs/query?node={node}")
        self.assertEqual(body["status"], "error")
        self.assertIn("unreachable", body["errorMessage"])
        self.assertEqual(server.CACHE.peek(("ql", node))[2], server.ERROR_TTL)
        self.fake.down.clear()
        self.age(("ql", node), server.ERROR_TTL + 1)
        for key in [k for k in server.CACHE._d if k[0] == "t"]:
            self.age(key, server.ERROR_TTL + 1)
        code, body = self.req(f"/tapi/logs/query?node={node}")
        self.assertEqual(body["status"], "ok")
        sent = [p for path, p in self.fake.calls if path == "logs/query"][-1]
        self.assertEqual((sent["name"], sent["classPath"]), ("Query Logs (Sqlite)", "QueryLogsSqlite.App"))
        self.assertEqual(server.CACHE.peek(("ql", node))[2], 600)

    def test_node_without_query_logger(self):
        code, body = self.req("/tapi/logs/query?node=cyberdyne.dns.home.arpa")
        self.assertIn("Query Logs app not found", body["errorMessage"])
        self.req("/tapi/logs/query?node=cyberdyne.dns.home.arpa")
        self.assertEqual(self.fake.count("apps/list"), 1)  # "has none" is remembered

    # --- blocking state freshness
    def settings_ttl(self, node="cyberdyne.dns.home.arpa"):
        return server.CACHE.peek(("t", "settings/get", (("node", node),)))[2]

    def test_settings_cached_briefly_after_a_pause_or_resume(self):
        self.req("/api/blocking")
        self.assertEqual(self.settings_ttl(), server.CACHE_S)
        code, _ = self.req("/tapi/settings/set", "POST", {"enableBlocking": True}, headers={"X-Dash": "1"})
        self.assertEqual(code, 200)
        self.req("/api/blocking")
        self.assertEqual(self.settings_ttl(), server.SETTLE_TTL)
        # other writes don't shorten it
        server.CACHE = server.TTLCache()
        server._settle_until = 0.0
        self.req("/tapi/cache/flush", "POST", {"node": "a"}, headers={"X-Dash": "1"})
        self.req("/api/blocking")
        self.assertEqual(self.settings_ttl(), server.CACHE_S)

    def test_settings_not_cached_past_the_end_of_a_pause(self):
        def stamp(offset):
            return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() + offset)) + ".1106773Z"

        def ttl_for(**settings):
            server.CACHE = server.TTLCache()
            self.fake.settings = settings
            self.req("/api/blocking")
            return self.settings_ttl()

        # 10 s of pause left: cached until just after it ends
        ttl = ttl_for(enableBlocking=False, temporaryDisableBlockingTill=stamp(10))
        self.assertTrue(9 <= ttl <= 13, ttl)
        # a long pause doesn't lengthen the normal cache time
        self.assertEqual(ttl_for(enableBlocking=False, temporaryDisableBlockingTill=stamp(3600)), server.CACHE_S)
        # the pause just ended but the node still says off: look again soon
        self.assertEqual(ttl_for(enableBlocking=False, temporaryDisableBlockingTill=stamp(-5)), 2)
        # an old end time on a node that is simply off: normal caching
        self.assertEqual(ttl_for(enableBlocking=False, temporaryDisableBlockingTill=stamp(-3600)), server.CACHE_S)
        self.assertEqual(ttl_for(enableBlocking=True, temporaryDisableBlockingTill=stamp(10)), server.CACHE_S)

    def test_parse_utc(self):
        self.assertEqual(server.parse_utc("2021-10-10T01:14:27.1106773Z"), 1633828467)
        self.assertEqual(server.parse_utc("2021-10-10T01:14:27Z"), 1633828467)
        for bad in (None, "", "soon", 5):
            self.assertIsNone(server.parse_utc(bad))

    def test_write_invalidates_section_cache(self):
        self.req("/tapi/allowed/list?node=a")
        self.req("/tapi/blocked/list?node=a")
        code, _ = self.req("/tapi/allowed/add", "POST", {"domain": "x.com", "node": "a"}, headers={"X-Dash": "1"})
        self.assertEqual(code, 200)
        self.req("/tapi/allowed/list?node=a")
        self.req("/tapi/blocked/list?node=a")
        self.assertEqual(self.fake.count("allowed/list"), 2)
        self.assertEqual(self.fake.count("blocked/list"), 1)

    # --- write allowlist
    def test_write_needs_x_dash(self):
        self.assertEqual(self.req("/tapi/cache/flush", "POST", {"node": "a"})[0], 403)

    def test_settings_writes_refused(self):
        h = {"X-Dash": "1"}
        # turning blocking off, any other setting, or a node target are all refused
        self.assertEqual(self.req("/tapi/settings/set", "POST", {"enableBlocking": False}, headers=h)[0], 400)
        self.assertEqual(self.req("/tapi/settings/set", "POST", {"enableBlocking": "false"}, headers=h)[0], 400)
        self.assertEqual(self.req("/tapi/settings/set", "POST", {}, headers=h)[0], 400)
        self.assertEqual(self.req("/tapi/settings/set", "POST", {"forwarders": "1.2.3.4"}, headers=h)[0], 403)
        self.assertEqual(self.req("/tapi/settings/set", "POST", {"enableBlocking": True, "node": "umbrel"}, headers=h)[0], 403)
        self.assertEqual(self.fake.count("settings/set"), 0)

    def test_pause_values_limited(self):
        h = {"X-Dash": "1"}
        for bad in ({"minutes": 0}, {"minutes": 12}, {"minutes": 65}, {"minutes": 1440}, {"minutes": "15; x"}, {}):
            self.assertEqual(self.req("/tapi/settings/temporaryDisableBlocking", "POST", bad, headers=h)[0], 400)
        self.assertEqual(self.req("/tapi/settings/temporaryDisableBlocking", "POST",
                                  {"minutes": 15, "node": "umbrel"}, headers=h)[0], 403)
        self.assertEqual(self.fake.count("settings/temporaryDisableBlocking"), 0)

    def test_pause_and_resume_go_to_primary_and_refresh_status(self):
        h = {"X-Dash": "1"}
        self.req("/api/blocking")
        before = self.fake.count("settings/get")
        code, _ = self.req("/tapi/settings/temporaryDisableBlocking", "POST", {"minutes": 15}, headers=h)
        self.assertEqual(code, 200)
        self.assertIn(("settings/temporaryDisableBlocking", {"minutes": "15"}), self.fake.calls)
        code, _ = self.req("/tapi/settings/set", "POST", {"enableBlocking": True}, headers=h)
        self.assertEqual(code, 200)
        self.assertIn(("settings/set", {"enableBlocking": "true"}), self.fake.calls)
        self.req("/api/blocking")  # the write dropped the cached settings, so this reads again
        self.assertGreater(self.fake.count("settings/get"), before)

    def test_bad_content_length_refused(self):
        for bad in ("abc", "-5"):
            conn = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=10)
            conn.putrequest("POST", "/tapi/cache/flush")
            conn.putheader("Authorization", "Bearer secret-key")
            conn.putheader("X-Dash", "1")
            conn.putheader("Content-Length", bad)
            conn.endheaders()
            resp = conn.getresponse()
            self.assertEqual(resp.status, 400)
            self.assertIn("Content-Length", json.loads(resp.read())["errorMessage"])
            conn.close()
        self.assertEqual(self.fake.count("cache/flush"), 0)

    def test_handler_error_answers_json_500(self):
        with mock.patch.object(server, "get_nodes", side_effect=RuntimeError("boom")), \
                mock.patch.object(server.traceback, "print_exc"):
            code, body = self.req("/api/nodes")
        self.assertEqual(code, 500)
        self.assertEqual(body["status"], "error")
        self.assertNotIn("boom", body["errorMessage"])  # details go to the log, not the client
        self.assertEqual(self.req("/api/health")[0], 200)  # and the server carries on

    def test_extra_params_refused(self):
        code, body = self.req("/tapi/blocked/add", "POST", {"domain": "x.com", "forwarders": "1.2.3.4"},
                              headers={"X-Dash": "1"})
        self.assertEqual(code, 403)
        self.assertIn("forwarders", body["errorMessage"])

    def test_unknown_read_path_refused(self):
        self.assertEqual(self.req("/tapi/settings/get")[0], 403)
        self.assertEqual(self.req("/tapi/admin/users/list")[0], 403)

    # --- summary
    def test_summary_shape(self):
        code, s = self.req("/api/summary")
        self.assertEqual(code, 200)
        self.assertEqual(s["cluster"]["totalQueries"], 300)
        self.assertEqual(s["cluster"]["blockedPct"], 10.0)
        self.assertEqual([n["short"] for n in s["nodes"]], ["cyberdyne", "umbrel"])
        self.assertTrue(all(n["reachable"] for n in s["nodes"]))
        self.assertEqual(s["nodes"][1]["stats"]["cachedPct"], 50.0)
        self.assertEqual(s["nodes"][0]["blocking"], {"enabled": True, "pausedUntil": None})
        self.assertEqual(s["errors"], [])

    def test_summary_node_down(self):
        self.fake.down.add("umbrel")
        _, s = self.req("/api/summary")
        umbrel = s["nodes"][1]
        self.assertFalse(umbrel["reachable"])
        self.assertIsNone(umbrel["stats"])
        self.assertIsNone(umbrel["blocking"])
        self.assertEqual([e["node"] for e in s["errors"]], ["umbrel"])

    def test_summary_bad_range(self):
        self.assertEqual(self.req("/api/summary?range=Forever")[0], 400)

    # --- drift
    def test_drift_force_rate_limited(self):
        with mock.patch.object(server.drift, "compute_drift", return_value={"ok": True, "sections": []}) as cd:
            self.req("/api/drift")
            self.req("/api/drift")
            self.req("/api/drift?force=1")  # within DRIFT_FORCE_MIN: served from cache
            self.assertEqual(cd.call_count, 1)
            with server.CACHE._lock:
                t, v, ttl = server.CACHE._d["drift"]
                server.CACHE._d["drift"] = (t - server.DRIFT_FORCE_MIN - 1, v, ttl)
            self.req("/api/drift?force=1")
            self.assertEqual(cd.call_count, 2)

    def test_incomplete_drift_is_retried_sooner(self):
        partial = {"ok": False, "sections": [], "errors": [{"node": "umbrel", "section": "apps", "error": "timed out"}]}
        with mock.patch.object(server.drift, "compute_drift", return_value=partial) as cd:
            self.req("/api/drift")
            self.assertEqual(server.CACHE.peek("drift")[2], server.DRIFT_ERROR_TTL)
            self.req("/api/drift")
            self.assertEqual(cd.call_count, 1)
            self.age("drift", server.DRIFT_ERROR_TTL + 1)
            self.req("/api/drift")
            self.assertEqual(cd.call_count, 2)
        with mock.patch.object(server.drift, "compute_drift", return_value={"ok": True, "sections": [], "errors": []}):
            self.age("drift", server.DRIFT_ERROR_TTL + 1)
            self.req("/api/drift")
            self.assertEqual(server.CACHE.peek("drift")[2], server.DRIFT_TTL)

    def test_summary_counts_failed_checks_apart_from_differences(self):
        server.CACHE.put("drift", {
            "ok": False, "generatedAt": "2026-10-14T00:58:00Z",
            "sections": [
                {"id": "settings", "title": "Settings", "ok": False, "diffs": [{"key": "forwarders", "values": {}}]},
                {"id": "apps", "title": "Apps", "ok": False, "diffs": []},
            ],
            "errors": [{"node": "umbrel", "section": "apps", "error": "timed out"}],
        }, server.DRIFT_TTL)
        _, s = self.req("/api/summary")
        self.assertEqual(s["drift"], {"ok": False, "differences": 1, "errors": 1,
                                      "checkedAt": "2026-10-14T00:58:00Z",
                                      "sections": {"settings": 1, "apps": 0}})


if __name__ == "__main__":
    unittest.main()
