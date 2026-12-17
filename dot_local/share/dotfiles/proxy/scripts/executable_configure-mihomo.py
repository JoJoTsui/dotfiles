#!/usr/bin/env python3
"""Apply Mihomo startup preferences via the controller API.

Reads defaults from config/startup.env, then:
  1. Sets the operation mode (rule / global / direct) and the IPv6 dial
     setting via PATCH /configs.
  2. If MIHOMO_PREFER_REGION is set, probes nodes matching that region in the
     selector group named by MIHOMO_PREFER_SELECTOR and pins the lowest-delay
     one into it via PUT /proxies/{group}.

With --check, the selected node is probed first and the full search runs only
when it no longer answers. The supervisor calls that on a timer: a node can
die without Mihomo restarting, and every request would fail until the next
restart.

Idempotent. Safe to re-run after Mihomo restarts (which loses in-memory state).
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import signal
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ENV_FILE = REPO_ROOT / "config" / "startup.env"

SOURCE_PREFIX_RE = re.compile(r"^\[[^\]]+\]\s*")
REGION_PATTERNS = {
    "us": re.compile(r"🇺🇸|美国|^US|United States|America", re.IGNORECASE),
    "jp": re.compile(r"🇯🇵|日本|^JP|^JPN|Japan|Tokyo|Osaka", re.IGNORECASE),
}
DEFAULT_SUBSCRIPTION_ORDER = ("良心云", "Gaom", "Fubq", "Dengx")


def region_matches(pattern: re.Pattern[str], name: str) -> bool:
    """Match the node name without its subscription-origin prefix."""
    return pattern.search(SOURCE_PREFIX_RE.sub("", name, count=1)) is not None


def subscription_batches(candidates: list[str], order: list[str]) -> list[tuple[str, list[str]]]:
    """Group candidates by source, preserving primary/fallback priority."""
    batches = [(label, []) for label in order]
    for name in candidates:
        source = order[0]
        for label in order[1:]:
            if name.startswith(f"[{label}] "):
                source = label
                break
        batches[order.index(source)][1].append(name)
    return [(label, names) for label, names in batches if names]


STRUCTURAL_NODES = {"DIRECT", "REJECT", "GLOBAL"}

# The outside service that answers with the exit IP and its country. The
# request travels through the proxy, so the answer describes where the
# traffic leaves rather than where this host is.
DEFAULT_EXIT_GEO_URL = "https://ifconfig.co/json"

# A dropped probe is retried once before a route is called dead: the
# supervisor acts on this answer every few minutes, and one transient
# failure must not replace a working route with an unmeasured one.
PROBE_RETRY_DELAY = 1.5


def load_defaults(path: Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())


def http(method: str, base: str, path: str, payload=None, timeout: float = 10.0):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        f"{base}{path}",
        data=data,
        method=method,
        headers={"Content-Type": "application/json"} if payload is not None else {},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read()
        return json.loads(body) if body else None


def prime_rule_sets(base: str) -> None:
    """Re-fetch rule sets that loaded empty.

    Mihomo pulls rule providers while it starts, and that first pull can fail
    when the resolver is not ready yet. An empty set matches nothing, so its
    rules stay inert until the next scheduled refresh -- a day away. Re-fetch
    the empty ones once, after startup has settled.
    """
    try:
        providers = http("GET", base, "/providers/rules") or {}
    except Exception:
        return
    for name, info in providers.get("providers", {}).items():
        if info.get("ruleCount"):
            continue
        print(f"rule set {name} is empty; re-fetching")
        encoded = urllib.parse.quote(name, safe="")
        try:
            http("PUT", base, f"/providers/rules/{encoded}", timeout=60.0)
        except Exception as error:
            print(f"rule set {name} could not be fetched: {error}", file=sys.stderr)


def probe_delay(base: str, name: str) -> int | None:
    """Round-trip delay of a proxy node in ms, or None when it does not answer."""
    encoded = urllib.parse.quote(name, safe="")
    try:
        r = http(
            "GET", base,
            f"/proxies/{encoded}/delay?timeout=4000&url=http://www.gstatic.com/generate_204",
            timeout=6.0,
        )
        delay = r.get("delay") if r else None
        return delay if isinstance(delay, int) else None
    except Exception:
        return None


def get_exit_ip(proxy_url: str, max_time: int = 8) -> str:
    """Check the selected route even when the caller inherited NO_PROXY."""
    result = subprocess.run(
        ["curl", "--fail", "--silent", "--show-error", "--proxy", proxy_url,
         "--noproxy", "", "--connect-timeout", "3", "--max-time", str(max_time),
         "https://api.ipify.org"],
        check=True, capture_output=True, text=True, timeout=max_time + 4,
    )
    return str(ipaddress.ip_address(result.stdout.strip()))


def route_health(proxy_url: str) -> tuple[bool, str]:
    """(reachable, exit IP) for a request made through the proxy.

    The controller's delay probe is not a health signal: some nodes answer
    the probe URL and still fail every real request, and some working nodes
    cannot reach the probe URL at all.

    The probe is retried once. A single dropped request must not discard a
    working node, because the supervisor acts on this answer and would
    replace a healthy route with an unmeasured one.
    """
    if not proxy_url:
        return False, ""
    for attempt in range(2):
        try:
            # The first attempt may wait out a slow node; the retry asks a
            # shorter question, so a dead node costs little of the
            # supervisor's measurement window.
            ip = get_exit_ip(proxy_url, 8 if attempt == 0 else 4)
        except Exception:
            ip = ""
        if ip:
            return True, ip
        if attempt == 0:
            time.sleep(PROBE_RETRY_DELAY)
    return False, ""


def exit_country(proxy_url: str) -> str:
    """The country the traffic leaves in, as an outside service sees it.

    The request goes through the proxy, so the answer describes where the
    traffic leaves rather than where this host is. A node's name states a
    region; only this answer states the country. A service that cannot
    answer leaves the exit unverified and returns an empty country.
    """
    url = os.environ.get("MIHOMO_EXIT_GEO_URL", DEFAULT_EXIT_GEO_URL)
    try:
        result = subprocess.run(
            ["curl", "--fail", "--silent", "--show-error", "--proxy", proxy_url,
             "--noproxy", "", "--connect-timeout", "3", "--max-time", "8", url],
            check=True, capture_output=True, text=True, timeout=12,
        )
        payload = json.loads(result.stdout)
    except Exception:
        return ""
    if not isinstance(payload, dict):
        return ""
    country = str(payload.get("country_iso") or payload.get("country_code") or "")
    if not country:
        named = str(payload.get("country") or "").strip()
        country = named if len(named) == 2 else ""
    return country.strip().upper()


def observe_route(proxy_url: str, required_countries: str = "") -> tuple[bool, str, str]:
    """(usable, exit IP, reason) for the route the proxy currently offers.

    Liveness is answered by the plain probe, so an outage at the country
    service cannot call a working route dead. The exit country is an extra
    requirement: a node whose traffic leaves somewhere else is not the route
    the device asked for, whatever its name says. A country the service
    cannot answer leaves the exit unverified rather than failed.
    """
    ok, ip = route_health(proxy_url)
    if not ok:
        return False, "", "no exit"
    countries = [c.strip().upper() for c in required_countries.split(",") if c.strip()]
    if not countries:
        return True, ip, ""
    country = exit_country(proxy_url)
    if not country:
        return True, ip, "exit country unverified"
    if country not in countries:
        return False, ip, f"exit country {country} is not {', '.join(countries)}"
    return True, ip, ""


def pin_node(base: str, selector: str, name: str) -> None:
    encoded = urllib.parse.quote(selector, safe="")
    http("PUT", base, f"/proxies/{encoded}", {"name": name})


def restore_node(base: str, selector: str, name: str | None) -> None:
    """Put the selector back where it was.

    Measuring a node pins it, so a round that finds nothing usable would
    otherwise leave the selector on the last node it tried.
    """
    if name:
        pin_node(base, selector, name)


def install_restore_handler(base: str, selector: str, name: str | None) -> None:
    """Return the selector to its node when the run is terminated.

    The supervisor measures the nodes under a timeout. A measurement cut
    short never reaches the end of the round, so the selector would keep the
    last node it pinned — a node the run had already found unusable.
    """
    def handler(signum, frame):
        # A second signal must not re-enter the restore.
        for received in (signal.SIGTERM, signal.SIGINT):
            signal.signal(received, signal.SIG_IGN)
        restore_node(base, selector, name)
        sys.exit(1)

    for received in (signal.SIGTERM, signal.SIGINT):
        signal.signal(received, handler)


# Group types answer /proxies like nodes do, but pinning a selector to another
# group would measure that group's own choice, not a node.
GROUP_TYPES = {"Selector", "URLTest", "Fallback", "LoadBalance", "Relay", "Compatible"}


def measure_nodes(base: str, selector: str, candidates: list[str], proxy_url: str,
                 required_countries: str = "") -> list[tuple[int, str]]:
    """Pin each candidate and keep the ones that actually serve traffic."""
    working: list[tuple[int, str]] = []
    for name in candidates:
        pin_node(base, selector, name)
        time.sleep(0.4)
        started = time.monotonic()
        ok, ip, reason = observe_route(proxy_url, required_countries)
        if not ok and not working:
            # The first candidates can fail while the proxy is still warming up.
            time.sleep(1.5)
            ok, ip, reason = observe_route(proxy_url, required_countries)
        if ok:
            elapsed = int((time.monotonic() - started) * 1000)
            suffix = f"  ({reason})" if reason else ""
            print(f"  {elapsed:>5} ms  {name}  exit {ip}{suffix}")
            working.append((elapsed, name))
        else:
            label = "no exit" if reason == "no exit" else "rejected"
            print(f"  {label:<9} {name}  ({reason})")
    return working


def wait_for_controller(base: str, deadline_s: float = 15.0) -> None:
    deadline = time.monotonic() + deadline_s
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        try:
            http("GET", base, "/version", timeout=1.0)
            return
        except Exception as e:
            last_err = e
            time.sleep(0.5)
    raise SystemExit(f"controller not reachable at {base}: {last_err}")


def main() -> int:
    env_path = Path(os.environ.get("STARTUP_ENV", DEFAULT_ENV_FILE))
    load_defaults(env_path)
    check_only = "--check" in sys.argv[1:]

    base = os.environ.get("MIHOMO_CONTROLLER", "http://127.0.0.1:9090")
    mode = os.environ.get("MIHOMO_MODE", "rule")
    ipv6 = os.environ.get("MIHOMO_IPV6", "true").strip().lower() not in ("0", "false", "no")
    proxy_url = os.environ.get("PROXY_HTTP", "http://127.0.0.1:7890")
    region = os.environ.get("MIHOMO_PREFER_REGION", "").strip()
    fast = os.environ.get("MIHOMO_DEPLOYMENT_FAST", "").strip().lower() in ("1", "true", "yes")
    selector = os.environ.get("MIHOMO_PREFER_SELECTOR", "GLOBAL").strip()
    # The exit country is a requirement when it is set: a node whose traffic
    # leaves somewhere else is not the route this device asked for, whatever
    # its name says. The region above stays a preference.
    required_countries = os.environ.get("MIHOMO_EXIT_COUNTRY", "").strip()
    # Named nodes are tried first, in the order they are named. An explicit
    # choice beats latency: a device may need one egress for its traffic.
    preferred = [name.strip() for name in
                 os.environ.get("MIHOMO_PREFER_NODES", "").split(",") if name.strip()]
    subscription_order = [name.strip() for name in
                          os.environ.get("MIHOMO_SUBSCRIPTION_ORDER", "").split(",")
                          if name.strip()]
    if not subscription_order:
        subscription_order = list(DEFAULT_SUBSCRIPTION_ORDER)
    if len(set(subscription_order)) != len(subscription_order):
        print("MIHOMO_SUBSCRIPTION_ORDER contains duplicate subscriptions", file=sys.stderr)
        return 1

    if mode not in ("rule", "global", "direct"):
        print(f"invalid MIHOMO_MODE: {mode}", file=sys.stderr)
        return 1

    wait_for_controller(base)
    print(f"setting mode: {mode}, ipv6: {ipv6}")
    http("PATCH", base, "/configs", {"mode": mode, "ipv6": ipv6})

    # Rule sets are pulled by Mihomo itself while it starts. Re-fetching an
    # empty one here would race that pull, so it waits for the periodic check.
    if check_only:
        prime_rule_sets(base)

    if not region and not preferred:
        print("MIHOMO_PREFER_REGION not set; skipping node selection")
        return 0

    if region and region not in REGION_PATTERNS:
        print(f"unsupported region: {region}", file=sys.stderr)
        return 1

    proxies = http("GET", base, "/proxies")["proxies"]
    if selector not in proxies:
        print(f"selector {selector!r} not found in profile", file=sys.stderr)
        return 1

    members = proxies[selector].get("all", [])
    pattern = REGION_PATTERNS.get(region)
    nodes = [n for n in members
             if n not in STRUCTURAL_NODES
             and proxies.get(n, {}).get("type") not in GROUP_TYPES]
    current = proxies[selector].get("now")
    if fast:
        # The temporary deployment proxy only needs a working default route to
        # fetch artifacts; measuring every candidate through an external exit
        # service can stall the deployment for minutes on a slow or blocked probe.
        print(f"deployment proxy keeps the default {selector} node")
        return 0
    install_restore_handler(base, selector, current)

    if check_only:
        ok, ip, reason = observe_route(proxy_url, required_countries)
        if ok:
            suffix = f" ({reason})" if reason else ""
            print(f"route is healthy through {current}: exit {ip}{suffix}")
            return 0
        print(f"route is not usable ({reason}); looking for a working node")

    # Named nodes are tried first, in the order they are named: an explicit
    # choice beats latency, because a device may need one egress.
    named = [n for n in preferred if n in nodes]
    unknown = [n for n in preferred if n not in nodes]
    if unknown:
        print("preferred node not in the selector: " + ", ".join(unknown))
    if named:
        print(f"testing {len(named)} preferred nodes in {selector} through the proxy...")
        working = measure_nodes(base, selector, named, proxy_url, required_countries)
        if working:
            elapsed, name = working[0]
            print(f"selecting {name} (preferred, {elapsed} ms) into {selector}")
            pin_node(base, selector, name)
            return 0
        print("no preferred node served traffic; falling back to the region choice")
        restore_node(base, selector, current)

    candidates = [n for n in nodes if pattern and region_matches(pattern, n) and n not in named]
    if region and not candidates:
        print(f"no {region} nodes in {selector}")

    if candidates:
        batches = subscription_batches(candidates, subscription_order)
        for index, (source, batch) in enumerate(batches):
            print(f"testing {len(batch)} {region} nodes from {source} in {selector} "
                  "through the proxy...")
            working = measure_nodes(base, selector, batch, proxy_url, required_countries)
            if working:
                elapsed, name = min(working)
                print(f"selecting {name} ({elapsed} ms) from {source} into {selector}")
                pin_node(base, selector, name)
                return 0
            if index + 1 < len(batches):
                print(f"no {region} node from {source} served traffic; trying the next subscription")
        print(f"no {region} node served traffic; falling back to other regions")
        restore_node(base, selector, current)

    # Preference, not a restriction: only now consider nodes outside the region.
    # A refreshed/supervised profile normally contains only the selected region.
    others = [n for n in nodes if not (pattern and region_matches(pattern, n)) and n not in named]
    if not others:
        print(f"no other node in {selector}; leaving selector unchanged")
        return 1 if check_only else 0

    print(f"testing {len(others)} other nodes in {selector} through the proxy...")
    working = measure_nodes(base, selector, others, proxy_url, required_countries)
    if not working:
        print("no node served traffic through the proxy; leaving selector unchanged")
        restore_node(base, selector, current)
        return 1 if check_only else 0

    elapsed, name = min(working)
    print(f"selecting {name} ({elapsed} ms) into {selector} "
          f"(no {region or 'preferred'} node was available)")
    pin_node(base, selector, name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
