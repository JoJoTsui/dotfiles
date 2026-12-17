"""The deployed controller helper carries its own route-health implementation."""
import contextlib
import importlib.util
import io
import os
from pathlib import Path
import signal
import subprocess
import unittest
from unittest import mock

SOURCE = Path(__file__).resolve().parents[1]
SCRIPT = SOURCE / "dot_local/share/dotfiles/proxy/scripts/executable_configure-mihomo.py"


class ProxyControllerTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("dotfiles_proxy_controller", SCRIPT)
        self.controller = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.controller)

    def test_health_uses_the_selected_proxy_despite_inherited_bypass(self):
        completed = subprocess.CompletedProcess([], 0, "203.0.113.8\n", "")
        with mock.patch.dict(os.environ, {"NO_PROXY": "*"}), mock.patch.object(
                self.controller.subprocess, "run", return_value=completed) as run:
            self.assertEqual(self.controller.route_health("http://127.0.0.1:7892"),
                             (True, "203.0.113.8"))
        arguments = run.call_args.args[0]
        self.assertEqual(arguments[arguments.index("--proxy") + 1], "http://127.0.0.1:7892")
        self.assertEqual(arguments[arguments.index("--noproxy") + 1], "")

    def test_failed_or_invalid_exit_responses_are_unhealthy(self):
        for response in (subprocess.CalledProcessError(7, "curl"),
                         subprocess.CompletedProcess([], 0, "captive portal", "")):
            with self.subTest(response=type(response).__name__):
                options = {"side_effect": response} if isinstance(response, Exception) else {"return_value": response}
                with mock.patch.object(self.controller.subprocess, "run", **options):
                    self.assertEqual(self.controller.route_health("http://127.0.0.1:7892"), (False, ""))

    def test_controller_startup_has_no_undeployed_import_dependency(self):
        with mock.patch.dict(os.environ, {"STARTUP_ENV": "/nonexistent", "MIHOMO_PREFER_REGION": ""}, clear=True), \
                mock.patch.object(self.controller, "wait_for_controller") as wait, \
                mock.patch.object(self.controller, "http") as request, \
                mock.patch.object(self.controller.sys, "argv", [str(SCRIPT)]), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(self.controller.main(), 0)
        wait.assert_called_once_with("http://127.0.0.1:9090")
        request.assert_called_once_with("PATCH", "http://127.0.0.1:9090", "/configs", {"mode": "rule", "ipv6": True})

    def run_selection(self, healthy, preferred="", required_countries="", delays=None,
                      nodes=None, region="us", fast=False):
        """Run main() against a fake controller; return the pin order and result."""
        delays = delays or {}
        nodes = nodes or ["US1", "US2", "JP1"]
        proxies = {
            # The held node is not a candidate, so the last pin can only be it
            # when a round put the selector back.
            "GLOBAL": {"type": "Selector", "now": "HELD1", "all": [*nodes, "♻️自动选择"]},
            **{name: {"type": "SS"} for name in nodes},
            "♻️自动选择": {"type": "URLTest"},
        }
        pinned = []
        clock = {"value": 0.0}

        def fake_http(method, base, path, payload=None, timeout=10.0):
            return {"proxies": proxies} if method == "GET" else {}

        def fake_pin(base, selector, name):
            pinned.append(name)

        def fake_health(proxy_url):
            node = pinned[-1] if pinned else ""
            clock["value"] += delays.get(node, 0.0)
            ok = bool(pinned) and node in healthy
            return (ok, "203.0.113.9" if ok else "")

        def fake_country(proxy_url):
            # The exit belongs to the node that is pinned while it is measured.
            return "CN" if pinned and pinned[-1] == "JP1" else "US"

        environment = {"STARTUP_ENV": "/nonexistent", "MIHOMO_PREFER_REGION": region,
                       "MIHOMO_PREFER_SELECTOR": "GLOBAL", "PROXY_HTTP": "http://127.0.0.1:7892",
                       "MIHOMO_PREFER_NODES": preferred, "MIHOMO_EXIT_COUNTRY": required_countries}
        if fast:
            environment["MIHOMO_DEPLOYMENT_FAST"] = "1"
        with mock.patch.dict(os.environ, environment, clear=True), \
                mock.patch.object(self.controller, "wait_for_controller"), \
                mock.patch.object(self.controller, "http", side_effect=fake_http), \
                mock.patch.object(self.controller, "pin_node", side_effect=fake_pin), \
                mock.patch.object(self.controller, "route_health", side_effect=fake_health), \
                mock.patch.object(self.controller, "exit_country", side_effect=fake_country), \
                mock.patch.object(self.controller.time, "sleep"), \
                mock.patch.object(self.controller.time, "monotonic", side_effect=lambda: clock["value"]), \
                mock.patch.object(self.controller.sys, "argv", [str(SCRIPT)]), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            result = self.controller.main()
        return result, pinned, output.getvalue()

    def test_deployment_fast_path_keeps_the_default_node_without_probing(self):
        result, pinned, output = self.run_selection(healthy=set(), fast=True)
        self.assertEqual(result, 0)
        self.assertEqual(pinned, [])
        self.assertIn("deployment proxy keeps the default GLOBAL node", output)

    def test_us_preference_wins_while_a_us_node_is_healthy(self):
        result, pinned, _ = self.run_selection(healthy={"US1", "US2", "JP1"})
        self.assertEqual(result, 0)
        self.assertEqual(set(pinned), {"US1", "US2"})
        self.assertNotIn("JP1", pinned)

    def test_primary_subscription_wins_over_a_faster_fallback(self):
        nodes = ["US primary", "[Gaom] US fallback"]
        result, pinned, output = self.run_selection(
            healthy=set(nodes), nodes=nodes, delays={"US primary": 0.05})
        self.assertEqual(result, 0)
        self.assertEqual(pinned[-1], "US primary")
        self.assertNotIn("[Gaom] US fallback", pinned)
        self.assertIn("from 良心云", output)

    def test_fallback_subscriptions_are_tried_in_catalog_order(self):
        nodes = ["US primary", "[Gaom] US fallback", "[Fubq] US last"]
        result, pinned, output = self.run_selection(
            healthy={"[Gaom] US fallback", "[Fubq] US last"}, nodes=nodes)
        self.assertEqual(result, 0)
        self.assertEqual(pinned[-1], "[Gaom] US fallback")
        self.assertNotIn("[Fubq] US last", pinned)
        self.assertIn("trying the next subscription", output)

    def test_the_next_subscription_serves_when_earlier_fallbacks_fail(self):
        nodes = ["US primary", "[Gaom] US fallback", "[Fubq] US last"]
        result, pinned, _ = self.run_selection(healthy={"[Fubq] US last"}, nodes=nodes)
        self.assertEqual(result, 0)
        self.assertEqual(pinned[-1], "[Fubq] US last")

    def test_japan_selection_uses_the_same_primary_first_policy(self):
        nodes = ["JP primary", "[Gaom] JP fallback", "US other"]
        result, pinned, _ = self.run_selection(
            healthy=set(nodes), nodes=nodes, region="jp", delays={"JP primary": 0.05})
        self.assertEqual(result, 0)
        self.assertEqual(pinned[-1], "JP primary")
        self.assertNotIn("[Gaom] JP fallback", pinned)
        self.assertNotIn("US other", pinned)

    def test_only_other_regions_are_used_when_no_us_node_serves(self):
        result, pinned, output = self.run_selection(healthy={"JP1"})
        self.assertEqual(result, 0)
        self.assertEqual(pinned[-1], "JP1")
        self.assertIn("falling back to other regions", output)
        # A group is never pinned: its own choice would be measured, not a node.
        self.assertNotIn("♻️自动选择", pinned)

    def test_a_named_node_is_tried_before_the_region_choice(self):
        result, pinned, output = self.run_selection(healthy={"US1", "US2", "JP1"},
                                                    preferred="US2")
        self.assertEqual(result, 0)
        self.assertEqual(pinned[0], "US2")
        self.assertIn("preferred", output)

    def test_a_named_node_that_does_not_serve_falls_back_to_the_region(self):
        result, pinned, output = self.run_selection(healthy={"US1"}, preferred="US2")
        self.assertEqual(result, 0)
        self.assertIn("no preferred node served traffic", output)
        self.assertIn("US1", pinned)

    def test_a_node_whose_exit_is_a_foreign_country_is_rejected(self):
        result, _, output = self.run_selection(healthy={"JP1"}, required_countries="US")
        self.assertEqual(result, 0)
        self.assertIn("exit country CN is not US", output)

    def test_the_selector_returns_to_the_node_it_held_when_nothing_serves(self):
        result, pinned, _ = self.run_selection(healthy=set())
        self.assertEqual(result, 0)
        # Measuring pins each candidate, so the selector must be put back. The
        # held node is not a candidate, so no measurement can pin it.
        self.assertEqual(pinned[-1], "HELD1")

    def test_a_named_node_keeps_its_order_over_a_faster_one(self):
        result, pinned, _ = self.run_selection(healthy={"US1", "US2"},
                                               preferred="US1,US2",
                                               delays={"US1": 0.05})
        self.assertEqual(result, 0)
        # The named order wins: the second name answers faster, and a
        # selection by latency would pin it last instead of the first name.
        self.assertEqual(pinned[-1], "US1")

    def test_the_probe_is_retried_once_before_a_route_is_called_dead(self):
        completed = subprocess.CompletedProcess([], 0, "203.0.113.8\n", "")
        with mock.patch.object(self.controller.subprocess, "run",
                               side_effect=[subprocess.CalledProcessError(7, "curl"), completed]) as run, \
                mock.patch.object(self.controller.time, "sleep"):
            self.assertEqual(self.controller.route_health("http://127.0.0.1:7892"),
                             (True, "203.0.113.8"))
        self.assertEqual(run.call_count, 2)

    def test_liveness_does_not_depend_on_the_country_service(self):
        with mock.patch.object(self.controller, "route_health", return_value=(False, "")), \
                mock.patch.object(self.controller, "exit_country", return_value="US") as country:
            ok, _, reason = self.controller.observe_route("http://127.0.0.1:7892", "US")
        self.assertFalse(ok)
        self.assertEqual(reason, "no exit")
        country.assert_not_called()

    def test_an_unanswerable_country_leaves_the_exit_unverified(self):
        with mock.patch.object(self.controller, "route_health", return_value=(True, "203.0.113.9")), \
                mock.patch.object(self.controller, "exit_country", return_value=""):
            ok, ip, reason = self.controller.observe_route("http://127.0.0.1:7892", "US")
        self.assertTrue(ok)
        self.assertEqual(ip, "203.0.113.9")
        self.assertEqual(reason, "exit country unverified")

    def test_the_run_guards_the_selector_against_a_termination(self):
        guarded = []
        with mock.patch.dict(os.environ, {"STARTUP_ENV": "/nonexistent",
                                          "MIHOMO_PREFER_REGION": "us",
                                          "MIHOMO_PREFER_SELECTOR": "GLOBAL",
                                          "PROXY_HTTP": "http://127.0.0.1:7892"}, clear=True), \
                mock.patch.object(self.controller, "wait_for_controller"), \
                mock.patch.object(self.controller, "http",
                                  side_effect=lambda method, base, path, payload=None, timeout=10.0:
                                  {"proxies": {"GLOBAL": {"type": "Selector", "now": "HELD1",
                                                          "all": ["US1"]},
                                               "US1": {"type": "SS"}}}
                                  if method == "GET" else {}), \
                mock.patch.object(self.controller, "install_restore_handler",
                                  side_effect=lambda base, selector, name: guarded.append((base, selector, name))), \
                mock.patch.object(self.controller, "route_health", return_value=(True, "203.0.113.9")), \
                mock.patch.object(self.controller.time, "sleep"), \
                mock.patch.object(self.controller.sys, "argv", [str(SCRIPT)]), \
                contextlib.redirect_stdout(io.StringIO()):
            self.controller.main()
        self.assertEqual(guarded, [("http://127.0.0.1:9090", "GLOBAL", "HELD1")])

    def test_a_terminated_run_returns_the_selector_to_its_node(self):
        restored = []
        previous = {}
        for received in (signal.SIGTERM, signal.SIGINT):
            previous[received] = signal.getsignal(received)
        try:
            with mock.patch.object(self.controller, "restore_node",
                                   side_effect=lambda base, selector, name: restored.append(name)), \
                    mock.patch.object(self.controller.sys, "exit") as exit_code:
                self.controller.install_restore_handler("http://127.0.0.1:9090", "GLOBAL", "US1")
                os.kill(os.getpid(), signal.SIGTERM)
        finally:
            for received, handler in previous.items():
                signal.signal(received, handler)
        self.assertEqual(restored, ["US1"])
        exit_code.assert_called_once_with(1)
