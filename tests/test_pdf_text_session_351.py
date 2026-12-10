import hashlib

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from openthesis.financial_sources.pdf_document_units import read_document_context


def _write_original(path, additional_text=""):
    writer = PdfWriter()
    font = writer._add_object(DictionaryObject({NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica")}))
    for index in range(34):
        page = writer.add_blank_page(width=400, height=300)
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"):
            DictionaryObject({NameObject("/F1"): font})})
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 20 250 Td (Fixture page {index + 1} {additional_text}) Tj ET".encode("ascii"))
        page[NameObject("/Contents")] = writer._add_object(stream)
    writer.write(path)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_native_text_reopens_after_first_checkpoint_and_reuses_an_isolated_reader(tmp_path):
    original = tmp_path / "original.pdf"
    checkpoint = tmp_path / "checkpoints"
    digest = _write_original(original)
    stop = False

    def interrupt(completed, _page_count, _status):
        nonlocal stop
        stop = completed == 16

    interrupted = read_document_context(str(original), checkpoint_dir=checkpoint, source_hash=digest,
                                        progress=interrupt, cancel_check=lambda: stop)
    assert interrupted.diagnostic_code == "DOCUMENT_CONTEXT_CANCELLED"
    assert interrupted.completed_pages == interrupted.timings["text_new_pages"] == 16

    resumed = read_document_context(str(original), checkpoint_dir=checkpoint, source_hash=digest)
    assert not resumed.diagnostic_code
    assert resumed.completed_pages == 34 and resumed.timings["text_reused_pages"] == 16
    assert resumed.timings["text_new_pages"] == 18
    assert "Fixture page 34" in resumed.page_texts[-1]
    assert len({item["worker_session_pid"] for item in resumed.worker_diagnostics}) == 1
    assert all(item["exit_code"] == 0 for item in resumed.worker_diagnostics)

    changed = tmp_path / "other.pdf"
    different = _write_original(changed, "changed")
    replaced = read_document_context(str(changed), checkpoint_dir=checkpoint, source_hash=different)
    assert not replaced.diagnostic_code
    assert replaced.timings["text_new_pages"] == 34 and replaced.timings["text_reused_pages"] == 0
    assert "changed" in replaced.page_texts[0]
