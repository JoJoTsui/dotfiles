"""Read a bounded text excerpt from a local office document for Yazi."""
import sys
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

# A hover should not unpack a whole workbook or a media-heavy presentation.
MAX_ARCHIVE = 32 * 1024 * 1024
MAX_XML = 2 * 1024 * 1024
MAX_TEXT = 32 * 1024


class DocumentTree(ElementTree.TreeBuilder):
    def doctype(self, *_):
        raise ValueError("Document type declarations are not supported")


def document_lines(archive):
    names = set(archive.namelist())
    remaining = MAX_XML

    def read_xml(name):
        nonlocal remaining
        part = archive.getinfo(name)
        if part.compress_type not in (ZIP_STORED, ZIP_DEFLATED) or part.file_size > remaining:
            raise ValueError("Unsupported compression or oversized document part")
        remaining -= part.file_size
        with archive.open(part) as source:
            parser = ElementTree.XMLParser(target=DocumentTree())
            return ElementTree.fromstring(source.read(part.file_size), parser=parser)

    if "xl/worksheets/sheet1.xml" in names:
        strings = []
        if "xl/sharedStrings.xml" in names:
            strings = ["".join(item.itertext()) for item in read_xml("xl/sharedStrings.xml")]
        for row in read_xml("xl/worksheets/sheet1.xml").iterfind(".//{*}row"):
            values = []
            for cell in row.findall("{*}c")[:32]:
                value = cell.findtext("{*}v", "")
                if cell.get("t") == "s":
                    value = strings[int(value)]
                elif cell.get("t") == "inlineStr":
                    value = "".join(cell.itertext())
                values.append(value[:256])
            yield " | ".join(values)
        return

    if "word/document.xml" in names:
        parts = ["word/document.xml"]
    elif "content.xml" in names:
        parts = ["content.xml"]
    else:
        parts = [f"ppt/slides/slide{i}.xml" for i in range(1, 11)]
    for part in parts:
        if part not in names:
            continue
        for node in read_xml(part).iter():
            if node.tag.rsplit("}", 1)[-1] in ("p", "h"):
                yield "".join(node.itertext())


def main(path):
    if not path.is_file() or path.stat().st_size > MAX_ARCHIVE:
        return
    with ZipFile(path) as archive:
        remaining = MAX_TEXT
        for line in document_lines(archive):
            text = " ".join(line.split())
            if not text:
                continue
            sys.stdout.buffer.write((text[:remaining - 1] + "\n").encode("utf-8"))
            remaining -= len(text) + 1
            if remaining <= 0:
                break


if __name__ == "__main__":
    try:
        main(Path(sys.argv[1]))
    except (BadZipFile, ElementTree.ParseError, IndexError, KeyError, OSError, RuntimeError, ValueError):
        sys.exit(1)
