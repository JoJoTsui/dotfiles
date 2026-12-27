"""Extract Markdown from one trusted local document without caching or OCR."""

import argparse
import asyncio
from pathlib import Path

import xberg


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("document", type=Path)
    path = parser.parse_args().document
    try:
        source = xberg.ExtractInput(
            kind="bytes", filename=path.name, bytes=path.read_bytes()
        )
        config = xberg.ExtractionConfig(
            use_cache=False, disable_ocr=True, output_format="markdown"
        )
        result = asyncio.run(xberg.extract(source, config))
    except (OSError, xberg.XbergError) as error:
        raise SystemExit(f"{path}: {error}") from error

    if result.errors or len(result.results) != 1:
        raise SystemExit(f"{path}: expected one successful extraction")
    content = result.results[0].content
    if not content.strip():
        raise SystemExit(f"{path}: no text extracted")
    print(content)


if __name__ == "__main__":
    main()
