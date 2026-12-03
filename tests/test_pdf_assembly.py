from pypdf import PdfReader, PdfWriter
import pytest

from veyl.pdf_assembly import stage_merge, stage_rearrange, stage_split


def pdf(path, widths):
    writer = PdfWriter()
    for width in widths:
        writer.add_blank_page(width=width, height=500)
    writer.write(path)
    return path


def widths(path):
    with path.open("rb") as stream:
        return [page.mediabox.width for page in PdfReader(stream).pages]


def test_ordered_assembly(tmp_path):
    a = pdf(tmp_path / "a.pdf", [100, 200])
    b = pdf(tmp_path / "b.pdf", [300])
    originals = [p.read_bytes() for p in (a, b)]
    merged, left, right, reordered = [tmp_path / n for n in ("m", "l", "r", "o")]
    stage_merge([b, a], merged)
    assert widths(merged) == [300, 100, 200]
    stage_split(merged, left, right, 1)
    assert widths(left) == [300]
    assert widths(right) == [100, 200]
    stage_rearrange(merged, reordered, [3, 1, 2])
    assert widths(reordered) == [200, 300, 100]
    with pytest.raises(FileExistsError):
        stage_merge([a, b], b)
    assert [p.read_bytes() for p in (a, b)] == originals


def test_invalid_orders_and_split_points(tmp_path):
    source = pdf(tmp_path / "input", [100, 200])
    output = tmp_path / "out"
    for order in ([1], [1, 1], [0, 2], [True, 2]):
        with pytest.raises(ValueError):
            stage_rearrange(source, output, order)
    for boundary in (0, 2, True):
        with pytest.raises(ValueError):
            stage_split(source, output, tmp_path / "part2", boundary)
    assert not output.exists()
