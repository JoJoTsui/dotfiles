"""Proxy release targets use the canonical platform and architecture names."""
from pathlib import Path
import subprocess
import tempfile
import unittest

SOURCE = Path(__file__).resolve().parents[1]


class ProxyTargetTests(unittest.TestCase):
    def test_supported_profiles_resolve_the_canonical_release_target(self):
        with tempfile.TemporaryDirectory(
                prefix="dotfiles-proxy-target-", dir="/tmp") as temporary:
            home = Path(temporary)
            for platform, release in (("linux", "linux"), ("wsl", "linux"), ("macos", "macos")):
                for machine, arch in (("x86_64", "x86_64"), ("arm64", "aarch64")):
                    with self.subTest(platform=platform, machine=machine):
                        script = (
                            "set -euo pipefail\n"
                            f"DEPLOY_SOURCE='{SOURCE}'\nDEPLOY_PLATFORM='{platform}'\n"
                            f"DEPLOY_ARCH='{machine}'\n"
                            f"export HOME='{home}'\n"
                            "fail() { echo \"$*\" >&2; exit 1; }\n"
                            f"source '{SOURCE}/deployment/releases.sh'\n"
                            f"source '{SOURCE}/deployment/proxy.sh'\n"
                            "proxy_target\n")
                        result = subprocess.run(["/bin/bash", "-c", script],
                                                capture_output=True, text=True, timeout=20)
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual(result.stdout, f"{release}-{arch}")

    def test_an_unsupported_platform_has_no_target(self):
        script = (
            "set -euo pipefail\n"
            f"DEPLOY_SOURCE='{SOURCE}'\nDEPLOY_PLATFORM='plan9'\nDEPLOY_ARCH='x86_64'\n"
            "fail() { echo \"$*\" >&2; exit 1; }\n"
            f"source '{SOURCE}/deployment/releases.sh'\n"
            f"source '{SOURCE}/deployment/proxy.sh'\n"
            "proxy_target || printf 'none\\n'\n")
        result = subprocess.run(["/bin/bash", "-c", script],
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "none\n")
