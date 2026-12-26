"""Yazi preview selection and rendering in disposable terminal sessions."""
import os
import re
import select
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]
FRAGMENT = SOURCE / "deployment/client-settings/yazi.toml"
PLUGIN = SOURCE / "dot_config/yazi/plugins/dotfiles-office.yazi"
YAZI = os.environ.get("DOTFILES_TEST_YAZI") or shutil.which("yazi")


def write_document(path, members):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as document:
        for name, data in members.items():
            document.writestr(name, data)


class OfficePreviewTests(unittest.TestCase):
    def extract(self, suffix, members):
        with tempfile.TemporaryDirectory(prefix="dotfiles-office-") as folder:
            path = Path(folder) / f"sample with spaces.{suffix}"
            write_document(path, members)
            result = subprocess.run(
                [sys.executable, "-I", "-S", str(PLUGIN / "preview.py"), str(path)],
                capture_output=True, check=False, timeout=10,
            )
            self.assertEqual({path}, set(path.parent.iterdir()))
            return result

    def test_sheet_shows_shared_and_inline_text_with_cached_values(self):
        result = self.extract("xlsx", {
            "xl/sharedStrings.xml": "<sst><si><t>Price</t></si></sst>",
            "xl/worksheets/sheet1.xml": (
                '<worksheet><row><c t="s"><v>0</v></c><c t="inlineStr"><is><t>Tea</t></is></c>'
                '<c><f>2+3</f><v>5</v></c></row></worksheet>'
            ),
        })
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, b"Price | Tea | 5\n")

    def test_slides_and_open_documents_preserve_unicode(self):
        for suffix, part in (("pptx", "ppt/slides/slide1.xml"), ("odt", "content.xml")):
            with self.subTest(suffix=suffix):
                result = self.extract(suffix, {part: "<body><p>Résumé</p><p>你好</p></body>"})
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.decode(), "Résumé\n你好\n")

    def test_declared_entities_and_large_compressed_members_are_rejected(self):
        for xml in ('<!DOCTYPE p [<!ENTITY x "expanded">]><p>&x;</p>', "<p>" + "x" * 2**22 + "</p>"):
            result = self.extract("docx", {"word/document.xml": xml})
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, b"")

    def test_long_document_returns_a_bounded_excerpt(self):
        result = self.extract("docx", {"word/document.xml": "<p>" + "a" * 100_000 + "</p>"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, b"a" * 32_767 + b"\n")


class TerminalPreviewTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="dotfiles-yazi-")
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.samples = self.home / "samples"
        self.samples.mkdir()
        self.config = self.home / ".config/yazi"
        self.config.mkdir(parents=True)
        shutil.copyfile(FRAGMENT, self.config / "yazi.toml")
        shutil.copytree(PLUGIN, self.config / "plugins" / PLUGIN.name)

    def check_preview(self, path, marker):
        if sys.platform == "win32" or not YAZI or not shutil.which("file"):
            self.skipTest("requires Yazi, file and a POSIX PTY")

        import pty
        import termios

        env = {"HOME": str(self.home), "PATH": os.environ["PATH"], "TERM": "xterm-256color",
               "LANG": "C.UTF-8", "COLORTERM": "truecolor", "XDG_RUNTIME_DIR": str(self.home)}
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        termios.tcsetwinsize(slave, (30, 126))
        try:
            process = subprocess.Popen([YAZI, str(path)], cwd=self.samples, env=env,
                                       stdin=slave, stdout=slave, stderr=slave)
        finally:
            os.close(slave)
        output = bytearray()
        deadline = time.monotonic() + 8
        try:
            while process.poll() is None and time.monotonic() < deadline:
                if not select.select([master], [], [], 0.1)[0]:
                    continue
                chunk = os.read(master, 65536)
                output.extend(chunk)
                # Reply to the terminal capabilities query without advertising a graphics protocol.
                if b"\x1b[c" in chunk or b"\x1b[0c" in chunk:
                    os.write(master, b"\x1b[?1;2c")
                screen = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", output.decode(errors="replace"))
                if re.search(marker, screen):
                    return
            self.fail(f"missing {marker!r} in Yazi output: {output[-1000:]!r}")
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=5)

    def test_preview_contains_text_from_the_document(self):
        path = self.samples / "report with spaces.docx"
        write_document(path, {"word/document.xml": '<w:p xmlns:w="urn:word"><w:t>BriefMarker</w:t></w:p>'})
        self.check_preview(path, "BriefMarker")

    def test_invalid_document_falls_back_to_file_information(self):
        path = self.samples / "damaged.docx"
        path.write_bytes(b"damaged")
        self.check_preview(path, "Classification")

    def test_long_text_wraps_in_preview_pane(self):
        path = self.samples / "brief.txt"
        path.write_text("A word " * 16 + "WrapMarker", encoding="utf-8")
        self.check_preview(path, "WrapMarker")

    @unittest.skipUnless(shutil.which("7zz") or shutil.which("7z"), "requires 7-Zip")
    def test_native_archive_preview_keeps_its_member_list(self):
        path = self.samples / "sample.zip"
        write_document(path, {"ArchiveMarker.txt": "sample"})
        self.check_preview(path, "ArchiveMarker")

    @unittest.skipUnless(shutil.which("chafa") and shutil.which("resvg"), "requires Chafa and resvg")
    def test_plain_terminal_renders_svg_as_unicode_blocks(self):
        path = self.samples / "shape.svg"
        path.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="128" height="128">'
            '<rect x="4" y="4" width="45" height="90" fill="red"/></svg>', encoding="utf-8",
        )
        self.check_preview(path, r"[\u2580-\u259f]")


if __name__ == "__main__":
    unittest.main()
