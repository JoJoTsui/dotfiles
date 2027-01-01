# Yazi terminal previews

Open Yazi in the terminal where you work. Run `ya env` in that same
terminal to see the active configuration, image adapter and available
[preview tools](https://yazi-rs.github.io/docs/installation/). Press
`Tab` on a file in Yazi to inspect its MIME type and selected previewer.
Use `J` and `K` to scroll the preview down and up.

| Content | Preview |
| --- | --- |
| Source, plain text, XML, YAML, TOML and SQL | Wrapped text with Yazi's syntax highlighter |
| JSON, newline-delimited JSON and JSON-based MIME types | Yazi's JSON previewer uses `jq` and falls back to text |
| ZIP, tar and other supported archives | Member list from the full `7z` or `7zz` executable |
| Images, SVG, fonts and high-efficiency image formats | Yazi's image renderer, `resvg` and ImageMagick |
| PDF | Page thumbnails from Poppler's `pdftoppm` |
| Video | Frame thumbnails from `ffprobe` and `ffmpeg` |
| Local DOCX, XLSX, PPTX, ODT, ODS and ODP files | Text excerpts from the [Office previewer](../dot_config/yazi/plugins/dotfiles-office.yazi/main.lua) |

The Office previewer starts `python3 -I -S` with the selected file as a
separate argument. It reads text from the ZIP container without extracting
files to disk, running macros, calculating formulas or following links in
the document. For XLSX it reads the first worksheet part and shows up to
32 cells per row. For PPTX it reads the first ten numbered slide parts.
The [reader](../dot_config/yazi/plugins/dotfiles-office.yazi/preview.py)
limits each preview to a 32 MiB archive, 2 MiB of XML and 32,768 characters.
Unreadable, encrypted or oversized documents fall back to file information.

## If a preview is missing

- Check the `file` and MIME test lines in `ya env`. Windows uses
  `YAZI_FILE_ONE` to locate the `usr\bin\file.exe` supplied by Git for Windows.
- The `7zz/7z` line checks two commands. A version in the second slot is
  enough for archive previews even if the first slot reports a missing file.
- Check the adapter inside the actual terminal or multiplexer.
  [Yazi detects graphics support](https://yazi-rs.github.io/docs/image-preview/)
  at startup. Recent Windows Terminal versions support Sixel. In a terminal
  without a graphics protocol, Chafa can draw images with Unicode blocks.
- If pressing `q` takes about five seconds, compare `ya env` inside the
  multiplexer and directly in the host terminal. Yazi 26.9.1 can
  [wait for a terminal capability reply](https://github.com/sxyazi/yazi/blob/v26.9.1/yazi-emulator/src/probe.rs#L44-L58)
  during shutdown, even after the preview has appeared.
- Check the path to `yazi.toml` in `ya env`. The default directory is
  `~/.config/yazi` on Unix and `%APPDATA%\yazi\config` on Windows.
  A custom `YAZI_CONFIG_HOME` changes where Yazi searches for both settings
  and plugins.
- If you already have your own `plugin.prepend_previewers`, the
  [settings merge](AGENT_SETTINGS.md) keeps that list. Copy any desired
  [preview rules](../deployment/client-settings/yazi.toml) into your list.
  The rules extend [Yazi's built-ins](https://yazi-rs.github.io/docs/configuration/yazi/#previewers).
