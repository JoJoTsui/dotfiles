"""Catppuccin Mocha source and simulated-home regressions."""
import json
import os
import shutil
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]
CHEZMOI = os.environ.get("DOTFILES_TEST_CHEZMOI") or shutil.which("chezmoi")
NU = os.environ.get("DOTFILES_TEST_NU") or shutil.which("nu")
TSPIN = os.environ.get("DOTFILES_TEST_TSPIN") or shutil.which("tspin")
BAT = os.environ.get("DOTFILES_TEST_BAT") or shutil.which("bat")
FISH = os.environ.get("DOTFILES_TEST_FISH") or shutil.which("fish")
NVIM = os.environ.get("DOTFILES_TEST_NVIM") or shutil.which("nvim")
LSD = os.environ.get("DOTFILES_TEST_LSD") or shutil.which("lsd")
SK = os.environ.get("DOTFILES_TEST_SK") or shutil.which("sk")

MOCHA = {
    "rosewater": "#f5e0dc", "flamingo": "#f2cdcd", "pink": "#f5c2e7",
    "mauve": "#cba6f7", "red": "#f38ba8", "maroon": "#eba0ac",
    "peach": "#fab387", "yellow": "#f9e2af", "green": "#a6e3a1",
    "teal": "#94e2d5", "sky": "#89dceb", "sapphire": "#74c7ec",
    "blue": "#89b4fa", "lavender": "#b4befe", "text": "#cdd6f4",
    "subtext1": "#bac2de", "subtext0": "#a6adc8", "overlay2": "#9399b2",
    "overlay1": "#7f849c", "overlay0": "#6c7086", "surface2": "#585b70",
    "surface1": "#45475a", "surface0": "#313244", "base": "#1e1e2e",
    "mantle": "#181825", "crust": "#11111b",
}
DERIVED = {"#24312b", "#3c2a32"}


def text(relative):
    return (SOURCE / relative).read_text(encoding="utf-8")


def load_json(relative):
    return json.loads(text(relative))


def load_toml(relative):
    return tomllib.loads(text(relative))


class CatppuccinSourceTests(unittest.TestCase):
    def test_shared_shell_terminal_and_prompt_are_mocha(self):
        defaults = {entry["name"]: entry for entry in load_toml(".chezmoidata.toml")["sharedShell"]["defaults"]}
        self.assertEqual(defaults["BAT_THEME"]["value"], "Catppuccin Mocha")
        self.assertEqual(defaults["BAT_CONFIG_DIR"]["suffix"], "bat")
        self.assertEqual(defaults["TAILSPIN_THEME"]["suffix"], "tailspin/theme.toml")
        fzf = defaults["FZF_DEFAULT_OPTS"]["value"]
        for color in ("#1E1E2E", "#313244", "#45475A", "#CBA6F7", "#CDD6F4"):
            self.assertIn(color, fzf)
        skim = defaults["SKIM_DEFAULT_OPTIONS"]["value"]
        for color in ("#1e1e2e", "#45475a", "#cba6f7", "#cdd6f4"):
            self.assertIn(color, skim)
        for relative in ("dot_env_core.tmpl", "dot_config/nushell/env.nu.tmpl"):
            self.assertIn("vivid generate catppuccin-mocha", text(relative))
            self.assertNotIn("generate dracula", text(relative))
        self.assertIn("theme \"catppuccin-mocha\"", text("dot_config/zellij/config.kdl.tmpl"))
        self.assertIn("theme = Catppuccin Mocha", text("dot_config/ghostty/config.ghostty.tmpl"))
        starship = load_toml("dot_config/starship.toml")
        self.assertEqual(starship["palette"], "catppuccin_mocha")
        self.assertEqual(starship["palettes"]["catppuccin_mocha"]["base"], MOCHA["base"])
        self.assertEqual(starship["palettes"]["catppuccin_mocha"]["mauve"], MOCHA["mauve"])

    def test_shell_and_cli_theme_assets_use_the_official_palette(self):
        nu = text("dot_config/nushell/catppuccin_mocha.nu")
        for color in MOCHA.values():
            self.assertIn(color, nu)
        self.assertIn("source catppuccin_mocha.nu", text("dot_config/nushell/config.nu"))
        atuin = load_toml("dot_config/atuin/config.toml")
        self.assertEqual(atuin["theme"]["name"], "catppuccin-mocha-mauve")
        for key in ("enter_accept", "network_connect_timeout", "network_timeout", "local_timeout",
                    "secrets_filter"):
            self.assertIn(key, atuin)
            self.assertNotIn(key, atuin["theme"])
        atuin_theme = load_toml("dot_config/atuin/themes/catppuccin-mocha-mauve.toml")
        self.assertEqual(atuin_theme["colors"]["Base"], MOCHA["text"])
        self.assertEqual(atuin_theme["colors"]["Title"], MOCHA["mauve"])
        bat = text("dot_config/bat/themes/Catppuccin Mocha.tmTheme")
        self.assertIn("<string>Catppuccin Mocha</string>", bat)
        self.assertIn(f"<string>{MOCHA['base']}</string>", bat)
        self.assertIn(f"<string>{MOCHA['text']}</string>", bat)
        delta = text("dot_config/git/catppuccin.gitconfig")
        self.assertIn('[delta "catppuccin-mocha"]', delta)
        self.assertIn("syntax-theme = Catppuccin Mocha", delta)
        self.assertIn("features = catppuccin-mocha", text("dot_gitconfig"))
        self.assertIn("theme: custom", text("deployment/client-settings/lsd-settings.yaml"))
        lsd_colors = text("dot_config/lsd/colors.yaml")
        self.assertIn('user: "#cba6f7"', lsd_colors)
        self.assertIn('default: "#cdd6f4"', lsd_colors)
        tailspin = load_toml("dot_config/tailspin/theme.toml")
        self.assertEqual(tailspin["numbers"]["style"]["fg"], "yellow")
        self.assertEqual(tailspin["paths"]["segment"]["fg"], "green")
        self.assertNotIn("#", text("dot_config/tailspin/theme.toml").split("[numbers]", 1)[1])

    def test_editors_and_developer_tuis_select_mocha(self):
        self.assertEqual(load_toml("deployment/client-settings/helix-settings.toml")["theme"],
                         "catppuccin_mocha")
        self.assertIn('"workbench.colorTheme": "Catppuccin Mocha"',
                      text("dot_vscode-server/data/Machine/settings.json.tmpl"))
        zed = load_json("deployment/client-settings/zed-settings.json")
        self.assertEqual(zed["theme"], "Catppuccin Mocha")
        self.assertTrue(zed["auto_install_extensions"]["catppuccin"])
        self.assertEqual(load_toml("deployment/client-settings/yazi-theme.toml")["flavor"]["dark"],
                         "catppuccin-mocha")
        flavor = SOURCE / "dot_config/yazi/flavors/catppuccin-mocha.yazi"
        for name in ("flavor.toml", "tmtheme.xml", "LICENSE", "LICENSE-tmtheme"):
            self.assertTrue((flavor / name).is_file(), name)
        lazygit = text("deployment/client-settings/lazygit-settings.yml")
        self.assertIn("selectedLineBgColor:", lazygit)
        self.assertIn(MOCHA["surface0"], lazygit)
        self.assertIn(MOCHA["mauve"], lazygit)
        gitui = text("dot_config/gitui/theme.ron")
        self.assertIn(f'selection_bg: Some("{MOCHA["surface2"]}")', gitui)
        self.assertIn(f'command_fg: Some("{MOCHA["text"]}")', gitui)
        self.assertIn("fish_config theme choose catppuccin-mocha --color-theme=dark",
                      text("dot_config/fish/conf.d/catppuccin-mocha.fish"))
        nvim = text("dot_config/nvim/after/plugin/catppuccin-mocha.lua")
        self.assertIn('vim.opt.background = "dark"', nvim)
        self.assertIn('vim.cmd.colorscheme("catppuccin")', nvim)

    def test_windows_terminal_uses_the_official_mocha_scheme_and_theme(self):
        scheme = load_json("deployment/catppuccin/windows-terminal/mocha.json")
        theme = load_json("deployment/catppuccin/windows-terminal/mochaTheme.json")
        self.assertEqual(scheme["name"], "Catppuccin Mocha")
        self.assertEqual(scheme["background"], MOCHA["base"].upper())
        self.assertEqual(scheme["foreground"], MOCHA["text"].upper())
        self.assertEqual(scheme["selectionBackground"], MOCHA["surface2"].upper())
        self.assertEqual(theme["name"], "Catppuccin Mocha")
        self.assertEqual(theme["window"]["applicationTheme"], "dark")
        windows = text("deployment/windows.ps1")
        self.assertIn("Merge-WindowsTerminalSettings", windows)
        # The merge walks the settings object, so the profile defaults are
        # reached through their properties rather than a dotted path.
        self.assertIn("PSObject.Properties['profiles']", windows)
        self.assertIn("PSObject.Properties['defaults']", windows)
        self.assertIn("'colorScheme' 'Catppuccin Mocha'", windows)
        self.assertIn("Microsoft.WindowsTerminal_8wekyb3d8bbwe", windows)

    def test_agent_themes_have_explicit_selections_and_files(self):
        codex = load_toml("deployment/client-settings/codex.toml")
        self.assertEqual(codex["tui"]["theme"], "catppuccin-mocha")
        self.assertIn('"theme": "custom:catppuccin-mocha"',
                      text("deployment/client-settings/claude-settings.json.tmpl"))
        self.assertEqual(load_json("dot_claude/themes/catppuccin-mocha.json")["base"], "dark")
        self.assertEqual(load_toml("deployment/client-settings/kimi-tui.toml")["theme"],
                         "catppuccin-mocha")
        self.assertEqual(load_json("dot_kimi-code/themes/catppuccin-mocha.json")["name"],
                         "catppuccin-mocha")
        self.assertIn('"theme": "catppuccin-mocha"',
                      text("deployment/client-settings/pi-settings.json.tmpl"))
        pi = load_json("deployment/client-settings/pi-theme.json")
        self.assertEqual(pi["appearance"], "dark")
        required = {
            "accent", "border", "borderAccent", "borderMuted", "success", "error", "warning",
            "muted", "dim", "text", "thinkingText", "selectedBg", "scrollbarTrack",
            "scrollbarThumb", "searchMatchBg", "searchMatchText", "userMessageBg",
            "userMessageText", "customMessageBg", "customMessageText", "customMessageLabel",
            "toolPendingBg", "toolSuccessBg", "toolErrorBg", "toolTitle", "toolOutput",
            "mdHeading", "mdLink", "mdLinkUrl", "mdCode", "mdCodeBlock", "mdCodeBlockBorder",
            "mdQuote", "mdQuoteBorder", "mdHr", "mdListBullet", "toolDiffAdded",
            "toolDiffRemoved", "toolDiffContext", "syntaxComment", "syntaxKeyword",
            "syntaxFunction", "syntaxVariable", "syntaxString", "syntaxNumber", "syntaxType",
            "syntaxOperator", "syntaxPunctuation", "thinkingOff", "thinkingMinimal",
            "thinkingLow", "thinkingMedium", "thinkingHigh", "thinkingXhigh", "thinkingMax",
            "bashMode",
        }
        self.assertTrue(required <= set(pi["colors"]), sorted(required - set(pi["colors"])))
        opencode = load_json("deployment/client-settings/opencode-cli.json")
        self.assertEqual(opencode["theme"], {"name": "catppuccin", "mode": "dark"})
        self.assertEqual(load_json("deployment/client-settings/minimax-tui-settings.json")["theme"],
                         "catppuccin-mocha/dark")
        self.assertEqual(load_json("dot_minimax/tui/themes/catppuccin-mocha.json")["appearance"],
                         "dark")
        qoder = load_json("deployment/client-settings/qoder-settings.json")
        self.assertEqual(qoder["ui"]["theme"], "Catppuccin Mocha")
        self.assertEqual(qoder["ui"]["customThemes"]["Catppuccin Mocha"]["background"]["primary"],
                         MOCHA["base"])
        # Qoder requires a custom theme to declare its type, and reports a
        # rejected setting on stderr, where the deployment reads the version.
        self.assertEqual(qoder["ui"]["customThemes"]["Catppuccin Mocha"]["type"], "custom")
        self.assertIn("codegraph", qoder["mcpServers"])
        self.assertEqual(load_json("deployment/client-settings/dsh-tui-theme.json")["theme"],
                         "catppuccin-mocha")
        self.assertEqual(load_json("dot_dsh-tui/themes/catppuccin-mocha.json")["base"], "dark")

    @unittest.skipUnless(os.name == "posix" and shutil.which("bash"), "requires Bash on Unix")
    def test_macos_lazygit_target_uses_its_native_config_directory(self):
        result = subprocess.run(
            ["/bin/bash", "-c",
             'source "$1/deployment/client-settings.sh"; DEPLOY_HOME=/tmp/device; DEPLOY_PLATFORM=macos; client_settings_target_path .config/lazygit/config.yml',
             "bash", str(SOURCE)], capture_output=True, text=True, timeout=30, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(),
                         "/tmp/device/Library/Application Support/lazygit/config.yml")

    def test_custom_agent_palettes_do_not_introduce_unrelated_colors(self):
        allowed = {color.lower() for color in MOCHA.values()} | DERIVED
        for relative in (
            "dot_claude/themes/catppuccin-mocha.json",
            "dot_kimi-code/themes/catppuccin-mocha.json",
            "deployment/client-settings/pi-theme.json",
            "dot_minimax/tui/themes/catppuccin-mocha.json",
            "dot_dsh-tui/themes/catppuccin-mocha.json",
            "deployment/client-settings/qoder-settings.json",
        ):
            colors = {value.lower() for value in _hex_values(load_json(relative))}
            self.assertTrue(colors <= allowed, (relative, sorted(colors - allowed)))


def _hex_values(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from _hex_values(item)
    elif isinstance(value, list):
        for item in value:
            yield from _hex_values(item)
    elif isinstance(value, str) and value.startswith("#"):
        yield value


@unittest.skipUnless(CHEZMOI and NU and os.name == "posix", "requires Chezmoi and Nu on Unix")
class CatppuccinDeploymentTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="dotfiles-catppuccin-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        vivid = self.bin / "vivid"
        vivid.write_text("#!/bin/sh\nprintf 'mocha-ls-colors'\n", encoding="utf-8")
        vivid.chmod(0o755)
        self.env = {
            "HOME": str(self.home), "PATH": f"{self.bin}:/usr/bin:/bin",
            "TERM": "xterm-256color", "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_DATA_HOME": str(self.home / ".local/share"),
            "XDG_STATE_HOME": str(self.home / ".local/state"),
            "XDG_CACHE_HOME": str(self.home / ".cache"),
            "DOTFILES_SKILLS_DIR": str(SOURCE / "tests/fixtures/skill-library"),
            "DOTFILES_CHEZMOI_BIN": CHEZMOI,
        }

    def deploy(self, bundles="developer,developer-portable,desktop"):
        result = subprocess.run(
            ["/bin/bash", str(SOURCE / "bootstrap.sh"), "--home", str(self.home),
             "--class", "linux", "--arch", "x86_64", "--apply-only", "--bundles", bundles],
            env=self.env, capture_output=True, text=True, timeout=90, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)

    def nu(self, script):
        result = subprocess.run(
            [NU, "--config", str(self.home / ".config/nushell/config.nu"),
             "--env-config", str(self.home / ".config/nushell/env.nu"), "-c", script],
            env=self.env, capture_output=True, text=True, timeout=30, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def test_simulated_home_receives_mocha_across_shells_editors_and_agents(self):
        self.deploy()
        posix = subprocess.check_output(
            ["/bin/sh", "-c", '. "$HOME/.env_core"; printf "%s\\n" "$BAT_THEME" "$LS_COLORS" "$FZF_DEFAULT_OPTS" "$TAILSPIN_THEME" "$SKIM_DEFAULT_OPTIONS"'],
            env=self.env, text=True).splitlines()
        self.assertEqual(posix[0], "Catppuccin Mocha")
        self.assertEqual(posix[1], "mocha-ls-colors")
        self.assertIn("selected-bg:#45475A", posix[2])
        self.assertEqual(posix[3], str(self.home / ".config/tailspin/theme.toml"))
        self.assertIn("current_bg:#45475a", posix[4])
        actual = json.loads(self.nu(
            '[$env.config.color_config.background $env.config.color_config.foreground '
            '$env.BAT_THEME $env.LS_COLORS $env.FZF_DEFAULT_OPTS $env.TAILSPIN_THEME '
            '$env.SKIM_DEFAULT_OPTIONS] | to json'))
        self.assertEqual(actual[:4], [MOCHA["base"], MOCHA["text"], "Catppuccin Mocha", "mocha-ls-colors"])
        self.assertIn("selected-bg:#45475A", actual[4])
        self.assertEqual(actual[5], str(self.home / ".config/tailspin/theme.toml"))
        self.assertIn("current_bg:#45475a", actual[6])
        if TSPIN:
            result = subprocess.run(
                [TSPIN, "--print", "--theme", str(self.home / ".config/tailspin/theme.toml"),
                 "--enable", "json"], input='{"key": 123}\n', env=self.env,
                capture_output=True, text=True, timeout=30, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
        if BAT:
            result = subprocess.run(
                [BAT, "--list-themes"], env=dict(self.env, BAT_CONFIG_DIR=str(self.home / ".config/bat")),
                capture_output=True, text=True, timeout=30, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Catppuccin Mocha", result.stdout.splitlines())
        if FISH:
            result = subprocess.run(
                [FISH, "--no-config", "-c",
                 f'source "{self.home}/.config/fish/conf.d/catppuccin-mocha.fish"; echo $fish_color_normal'],
                env=self.env, capture_output=True, text=True, timeout=30, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(result.stdout.startswith("cdd6f4"), result.stdout)
        if NVIM:
            result = subprocess.run(
                [NVIM, "--headless", "-u", "NORC",
                 "+lua print(vim.g.colors_name); print(vim.api.nvim_get_hl(0, {name='Normal', link=false}).bg)", "+qa"],
                env=self.env, capture_output=True, text=True, timeout=30, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr.splitlines(), ["catppuccin", "1973806"])
        if LSD:
            result = subprocess.run(
                [LSD, "--config-file", str(self.home / ".config/lsd/config.yaml"),
                 "--color", "always", "--icon", "never", "-1", str(SOURCE)],
                env=self.env, capture_output=True, text=True, timeout=30, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
        if SK:
            result = subprocess.run(
                [SK, "--filter", "catppuccin"], input="catppuccin\nother\n",
                env=dict(self.env, SKIM_DEFAULT_OPTIONS=actual[6]),
                capture_output=True, text=True, timeout=30, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.splitlines(), ["catppuccin"])
        for relative in (
            ".config/atuin/themes/catppuccin-mocha-mauve.toml",
            ".config/bat/themes/Catppuccin Mocha.tmTheme",
            ".config/git/catppuccin.gitconfig", ".config/helix/config.toml",
            ".config/yazi/flavors/catppuccin-mocha.yazi/flavor.toml",
            ".config/lazygit/config.yml", ".config/lsd/config.yaml", ".config/lsd/colors.yaml",
            ".config/gitui/theme.ron",
            ".config/fish/conf.d/catppuccin-mocha.fish",
            ".config/nvim/after/plugin/catppuccin-mocha.lua",
            ".claude/themes/catppuccin-mocha.json", ".kimi-code/themes/catppuccin-mocha.json",
            ".pi/agent/themes/catppuccin-mocha.json", ".minimax/tui/themes/catppuccin-mocha.json",
            ".dsh-tui/themes/catppuccin-mocha.json",
        ):
            self.assertTrue((self.home / relative).is_file(), relative)
        self.assertIn("theme: custom", (self.home / ".config/lsd/config.yaml").read_text())
        self.assertEqual(json.loads((self.home / ".config/opencode/cli.json").read_text())["theme"],
                         {"name": "catppuccin", "mode": "dark"})
        self.assertEqual(json.loads((self.home / ".config/zed/settings.json").read_text())["theme"],
                         "Catppuccin Mocha")
        self.assertEqual(json.loads((self.home / ".minimax/tui/tui-settings.json").read_text())["theme"],
                         "catppuccin-mocha/dark")
        self.assertEqual(json.loads((self.home / ".dsh-tui/theme.json").read_text())["theme"],
                         "catppuccin-mocha")
        self.assertEqual(tomllib.loads((self.home / ".codex/config.toml").read_text())["tui"]["theme"],
                         "catppuccin-mocha")
        self.assertEqual(tomllib.loads((self.home / ".kimi-code/tui.toml").read_text())["theme"],
                         "catppuccin-mocha")
        self.assertEqual(json.loads((self.home / ".pi/agent/settings.json").read_text())["theme"],
                         "catppuccin-mocha")
        self.assertEqual(json.loads((self.home / ".claude/settings.json").read_text())["theme"],
                         "custom:catppuccin-mocha")

    def test_optional_editor_and_developer_themes_stay_inside_their_bundles(self):
        self.deploy(bundles="none")
        for relative in (
            ".config/zed/settings.json", ".config/fish/conf.d/catppuccin-mocha.fish",
            ".config/nvim/after/plugin/catppuccin-mocha.lua", ".config/yazi/theme.toml",
            ".config/lazygit/config.yml", ".config/lsd/config.yaml", ".config/lsd/colors.yaml",
            ".config/gitui/theme.ron",
        ):
            self.assertFalse((self.home / relative).exists(), relative)

    def test_existing_device_theme_preferences_survive_the_default_merge(self):
        device = {
            ".codex/config.toml": '[tui]\ntheme = "device-theme"\n',
            ".claude/settings.json": '{"theme":"device-theme","deviceSetting":true}\n',
            ".kimi-code/tui.toml": 'theme = "device-theme"\n',
            ".pi/agent/settings.json": '{"theme":"device-theme","deviceSetting":true}\n',
            ".config/opencode/cli.json": '{"theme":{"name":"device-theme","mode":"light"},"deviceSetting":true}\n',
            ".minimax/tui/tui-settings.json": '{"theme":"device-theme","deviceSetting":true}\n',
            ".dsh-tui/theme.json": '{"theme":"device-theme","deviceSetting":true}\n',
            ".config/zed/settings.json": '{"theme":"device-theme","deviceSetting":true}\n',
            ".config/helix/config.toml": 'theme = "device-theme"\n[editor]\nline-number = "relative"\n',
            ".config/yazi/theme.toml": '[flavor]\ndark = "device-theme"\n[manager]\nshow_hidden = true\n',
            ".config/lazygit/config.yml": (
                'gui:\n  theme:\n    selectedLineBgColor: ["#000000"]\n'
                '  expandFocusedSidePanel: true\n'),
            ".config/lsd/config.yaml": 'color:\n  theme: device-theme\nicons:\n  when: never\n',
            ".qoder/settings.json": '{"ui":{"theme":"device-theme"},"mcpServers":{"device":{"command":"device-mcp"}}}\n',
        }
        for relative, content in device.items():
            path = self.home / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        self.deploy(bundles="desktop,developer,developer-portable")
        self.assertEqual(tomllib.loads((self.home / ".codex/config.toml").read_text())["tui"]["theme"],
                         "device-theme")
        for relative in (".claude/settings.json", ".pi/agent/settings.json",
                         ".minimax/tui/tui-settings.json", ".dsh-tui/theme.json",
                         ".config/zed/settings.json"):
            data = json.loads((self.home / relative).read_text())
            self.assertEqual(data["theme"], "device-theme", relative)
            self.assertTrue(data["deviceSetting"], relative)
        self.assertEqual(tomllib.loads((self.home / ".kimi-code/tui.toml").read_text())["theme"],
                         "device-theme")
        opencode = json.loads((self.home / ".config/opencode/cli.json").read_text())
        self.assertEqual(opencode["theme"], {"name": "device-theme", "mode": "light"})
        self.assertTrue(opencode["deviceSetting"])
        self.assertEqual(opencode["$schema"], "https://opencode.ai/v2/cli.json")
        helix = tomllib.loads((self.home / ".config/helix/config.toml").read_text())
        self.assertEqual(helix["theme"], "device-theme")
        self.assertEqual(helix["editor"]["line-number"], "relative")
        yazi = tomllib.loads((self.home / ".config/yazi/theme.toml").read_text())
        self.assertEqual(yazi["flavor"]["dark"], "device-theme")
        self.assertTrue(yazi["manager"]["show_hidden"])
        lazygit = (self.home / ".config/lazygit/config.yml").read_text()
        self.assertIn("#000000", lazygit)
        self.assertIn("expandFocusedSidePanel: true", lazygit)
        self.assertIn("#cba6f7", lazygit)
        lsd = (self.home / ".config/lsd/config.yaml").read_text()
        self.assertIn("theme: device-theme", lsd)
        self.assertIn("when: never", lsd)
        qoder = json.loads((self.home / ".qoder/settings.json").read_text())
        self.assertEqual(qoder["ui"]["theme"], "device-theme")
        self.assertIn("device", qoder["mcpServers"])
        self.assertIn("codegraph", qoder["mcpServers"])


if __name__ == "__main__":
    unittest.main()
