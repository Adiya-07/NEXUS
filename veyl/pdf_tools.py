"""Page-level PDF tools. The original is never edited in place."""
from pathlib import Path
from pypdf import PdfReader, PdfWriter
from .editing import transform_file
from .path_policy import AccessPolicy, PathDenied, prepare_paths
from .permissions import RiskTier

MAX_BYTES = 100 * 1024 * 1024
MAX_PAGES = 10000


def _reader(stream):
    reader = PdfReader(stream, strict=True)
    if reader.is_encrypted:
        raise PathDenied("Encrypted PDFs are not supported yet.")
    if not 1 <= len(reader.pages) <= MAX_PAGES:
        raise PathDenied("PDF must have between 1 and 10000 pages.")
    return reader


def _check_size(path):
    if path.stat().st_size > MAX_BYTES:
        raise PathDenied("PDF exceeds the initial 100 MiB limit.")


def pdf_page_count(source):
    args = prepare_paths("pdf_page_count", {"source": source}, AccessPolicy.load())
    path = Path(args["source"])
    _check_size(path)
    with path.open("rb") as stream:
        return len(_reader(stream).pages)


def _signature(page):
    return (int(page.rotation) % 360, tuple(page.mediabox))


def _export(source, destination, mode, first, last=None, angle=None):
    name = {"rotate": "pdf_rotate", "remove": "pdf_remove", "extract": "pdf_extract"}[mode]
    args = prepare_paths(name, {"source": source, "destination": destination}, AccessPolicy.load())
    _check_size(Path(args["source"]))
    expected = []

    def transform(snapshot, output):
        _check_size(snapshot)
        with snapshot.open("rb") as stream:
            reader = _reader(stream)
            root = reader.trailer["/Root"]
            if "/AcroForm" in root or "/Perms" in root:
                raise PathDenied("Forms and certified PDFs are not supported for editing yet.")
            count = len(reader.pages)
            if type(first) is not int or not 1 <= first <= count:
                raise PathDenied(f"Page number must be between 1 and {count}.")
            if mode == "extract":
                if type(last) is not int or not first <= last <= count:
                    raise PathDenied("Invalid inclusive page range.")
                indices = range(first - 1, last)
            elif mode == "remove":
                if count == 1:
                    raise PathDenied("Cannot remove the only page.")
                indices = [i for i in range(count) if i != first - 1]
            else:
                if type(angle) is not int or angle not in (90, 180, 270):
                    raise PathDenied("Use 90, 180 or 270 degrees clockwise.")
                indices = range(count)
            writer = PdfWriter()
            for index in indices:
                original = reader.pages[index]
                rotation, box = _signature(original)
                rotate = mode == "rotate" and index == first - 1
                expected.append(((rotation + angle) % 360 if rotate else rotation, box))
                page = writer.add_page(original)
                if rotate:
                    page.rotate(angle)
            with output.open("xb") as target:
                writer.write(target)

    def validate(output):
        _check_size(output)
        with output.open("rb") as stream:
            return bool(expected) and [_signature(p) for p in _reader(stream).pages] == expected

    return transform_file(args["source"], args["destination"], transform, validate)


def pdf_rotate(source, destination, page, angle):
    return _export(source, destination, "rotate", page, angle=angle)


def pdf_remove(source, destination, page):
    return _export(source, destination, "remove", page)


def pdf_extract(source, destination, start, end):
    return _export(source, destination, "extract", start, last=end)


def _entry(fn, tier, description, **properties):
    schema = {"source": {"type": "string"}, **properties}
    return {"fn": fn, "tier": tier, "description": description,
            "input_schema": {"type": "object", "properties": schema,
                             "required": list(schema)}}


_PAGE = {"type": "integer", "minimum": 1, "maximum": MAX_PAGES}
_DEST = {"type": "string"}
PDF_TOOLS = {
    "pdf_page_count": _entry(pdf_page_count, RiskTier.READ_ONLY, "Count PDF pages."),
    "pdf_rotate": _entry(pdf_rotate, RiskTier.REVERSIBLE_WRITE, "Rotate one page clockwise in a new PDF.",
                         destination=_DEST, page=_PAGE, angle={"type": "integer", "enum": [90, 180, 270]}),
    "pdf_remove": _entry(pdf_remove, RiskTier.REVERSIBLE_WRITE, "Export a new PDF without one page.",
                         destination=_DEST, page=_PAGE),
    "pdf_extract": _entry(pdf_extract, RiskTier.REVERSIBLE_WRITE, "Export an inclusive page range.",
                          destination=_DEST, start=_PAGE, end=_PAGE),
}
