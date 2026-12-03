"""Page assembly for private staging directories owned by the editing engine."""
from contextlib import ExitStack
from pypdf import PdfWriter

from .path_policy import PathDenied
from .pdf_tools import MAX_PAGES, _check_size, _reader, _signature


def _open_snapshot(stack, path):
    _check_size(path)
    reader = _reader(stack.enter_context(path.open("rb")))
    if any(key in reader.trailer["/Root"] for key in ("/AcroForm", "/Perms")):
        raise PathDenied("Forms and certified PDFs cannot be edited.")
    return reader


def _write_pages(output, pages):
    expected = []
    writer = PdfWriter()
    for page in pages:
        expected.append(_signature(page))
        writer.add_page(page)
    with output.open("xb") as stream:
        writer.write(stream)
    _check_size(output)
    with output.open("rb") as stream:
        if [_signature(page) for page in _reader(stream).pages] != expected:
            raise PathDenied("PDF page verification failed.")


def stage_merge(snapshots, output):
    """Concatenate snapshots in the exact order supplied by the caller."""
    if not 2 <= len(snapshots) <= MAX_PAGES:
        raise PathDenied("Specify two or more PDFs in order.")
    with ExitStack() as stack:
        readers = [_open_snapshot(stack, path) for path in snapshots]
        if sum(len(reader.pages) for reader in readers) > MAX_PAGES:
            raise PathDenied("Merged PDF exceeds the page limit.")
        _write_pages(output, (page for reader in readers for page in reader.pages))


def stage_split(snapshot, first_output, second_output, after):
    """Stage two contiguous parts. The caller owns the entire temporary directory."""
    with ExitStack() as stack:
        pages = _open_snapshot(stack, snapshot).pages
        if type(after) is not int or not 1 <= after < len(pages):
            raise PathDenied("Split after a page before the final page.")
        _write_pages(first_output, (pages[i] for i in range(after)))
        _write_pages(second_output, (pages[i] for i in range(after, len(pages))))


def stage_rearrange(snapshot, output, order):
    """Require a complete, explicit, one-based permutation."""
    with ExitStack() as stack:
        pages = _open_snapshot(stack, snapshot).pages
        if (len(order) != len(pages) or any(type(i) is not int for i in order)
                or set(order) != set(range(1, len(pages) + 1))):
            raise PathDenied("List every page exactly once.")
        _write_pages(output, (pages[i - 1] for i in order))
