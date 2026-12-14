"""Offline regression tests for document ingestion and retrieval."""

from contextlib import closing
from io import BytesIO
from pathlib import Path
import sqlite3
import json
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import pymupdf
from docx import Document
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

import ingestion
import kb
import ocr


def mixed_pdf():
    with pymupdf.open() as doc:
        native = doc.new_page(width=300, height=300)
        native.insert_text((25, 90), "Native handbook")
        image = native.get_pixmap().tobytes("png")
        scan = doc.new_page(width=300, height=300)
        scan.insert_image(scan.rect, stream=image)
        doc.new_page(width=300, height=300)
        numbered = doc.new_page(width=300, height=300)
        numbered.insert_image(numbered.rect, stream=image)
        numbered.insert_text((120, 285), "4")
        return doc.tobytes()


class IngestionTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for module, attr, filename in (
            (ingestion, "STORE", "uploads.sqlite3"), (kb, "VECTOR_CACHE", "vectors.sqlite3")
        ):
            redirect = patch.object(module, attr, Path(folder.name) / filename)
            redirect.start()
            self.addCleanup(redirect.stop)

    def test_pdf_preserves_page_numbers_across_blank_pages(self):
        pdf = PdfWriter()
        pdf.add_blank_page(300, 300)
        page = pdf.add_blank_page(300, 300)
        font = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        })
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})
        })
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 12 Tf 20 210 Td (Juniper Room) Tj ET")
        page[NameObject("/Contents")] = pdf._add_object(stream)
        data = BytesIO()
        pdf.write(data)
        doc = ingestion.extract_document("rooms.pdf", data.getvalue())
        self.assertEqual(doc["skipped_pages"], ["Page 1"])
        self.assertEqual(doc["sections"][0].heading, "Page 2")
        self.assertIn("Juniper Room", doc["sections"][0].passage)

    def test_docx_table_under_heading(self):
        word = Document()
        word.add_heading("Shipping", level=1)
        word.add_paragraph("Collection times")
        row = word.add_table(rows=1, cols=2).rows[0]
        row.cells[0].text, row.cells[1].text = "Blue crate", "14:45"
        data = BytesIO()
        word.save(data)
        section = ingestion.extract_document("time.docx", data.getvalue())["sections"][0]
        self.assertEqual(section.heading, "Shipping")
        self.assertIn("Blue crate | 14:45", section.passage)

    @patch("ocr.ensure_models")
    @patch("ocr.recognize", side_effect=["ห้องมะลิ ชั้น 17", "Orchid arrives Friday"])
    def test_mixed_scans_avoid_native_and_blank_pages(self, recognize, ensure):
        data = mixed_pdf()
        doc, created = ingestion.ingest("mixed.pdf", data, Mock())
        self.assertTrue(created)
        self.assertEqual(doc["ocr_pages"], ["Page 2", "Page 4"])
        self.assertEqual(doc["skipped_pages"], ["Page 3"])
        self.assertEqual([(s.heading, s.passage) for s in doc["sections"]], [
            ("Page 1", "Native handbook"), ("Page 2", "ห้องมะลิ ชั้น 17"),
            ("Page 4", "Orchid arrives Friday")
        ])
        self.assertEqual(ingestion.ingest("mixed.pdf", data, self.fail), (doc, False))
        self.assertEqual(recognize.call_count, 2)
        ensure.assert_called_once()

    def test_ocr_failure_does_not_publish_partial_document(self):
        with patch("ocr.ensure_models", side_effect=RuntimeError("OCR offline")):
            with self.assertRaisesRegex(RuntimeError, "OCR offline"):
                ingestion.ingest("broken.pdf", mixed_pdf(), self.fail)
        self.assertEqual(ingestion.load_uploads(), [])

    def test_corrupt_ocr_download_is_rejected(self):
        with patch.object(ocr, "TESSDATA", ingestion.STORE.parent / "models"), \
                patch("ocr.urlopen", return_value=BytesIO(b"bad data")):
            with self.assertRaisesRegex(RuntimeError, "verification"):
                ocr.ensure_models()
            self.assertEqual(list(ocr.TESSDATA.iterdir()), [])

    def test_ocr_config_and_raster_limit(self):
        page = Mock()
        page.rect.width, page.rect.height = 600, 3200
        page.get_textpage_ocr.return_value.extractText.return_value = "  มะลิ Orchid "
        self.assertEqual(ocr.recognize(page), "มะลิ Orchid")
        page.get_textpage_ocr.assert_called_once_with(
            language="tha+eng", full=True, dpi=72, tessdata=str(ocr.TESSDATA)
        )

    def test_upload_can_be_reopened_and_searched_without_reindexing(self):
        name = "คู่มือ #1.md"
        data = "# ห้องประชุม\nชั้น 17\n## Atlas\nJuniper Room".encode()
        with patch.object(kb, "embed_texts", return_value=[[1., 0.], [0., 1.]]) as embed:
            doc, created = ingestion.ingest(name, data, kb.build_vector_index)
            self.assertTrue(created)
            self.assertEqual(ingestion.ingest(name, data, kb.build_vector_index), (doc, False))
            self.assertEqual(ingestion.load_uploads(), [doc])
            index_docs = ingestion.load_uploads()
            vectors = kb.build_vector_index(index_docs)
            embed.assert_called_once()
        with closing(sqlite3.connect(":memory:")) as index:
            kb.build_index(index, index_docs)
            hits = kb.retrieve(index, "Juniper", "hybrid", vectors, [0., 1.])
            self.assertEqual(hits[0].source, "uploads/คู่มือ %231.md#section-2")
            self.assertEqual(hits[1].passage, "ชั้น 17")
        with self.assertRaises(ingestion.UploadError):
            ingestion.ingest(name, b"different", self.fail)

    def test_invalid_files_and_index_failures_do_not_publish(self):
        for name, data in [("bad.pdf", b"invalid"), ("bad.docx", b"invalid"),
                           ("empty.md", b" "), ("../escape.md", b"x"), ("file.exe", b"x")]:
            with self.subTest(name=name), self.assertRaises(ingestion.UploadError):
                ingestion.ingest(name, data, self.fail)
        with self.assertRaisesRegex(RuntimeError, "offline"):
            ingestion.ingest("a.md", b"text", Mock(side_effect=RuntimeError("offline")))
        self.assertEqual(ingestion.load_uploads(), [])

    @patch("kb.embed_texts")
    def test_reindex_bypasses_cache_and_preserves_last_good_vectors(self, embed):
        embed.return_value = [[1., 0.]]
        doc, _ = ingestion.ingest("มะลิ.md", b"Orchid schedule", kb.build_vector_index)
        embed.side_effect = RuntimeError("quota")
        with self.assertRaisesRegex(RuntimeError, "quota"):
            kb.manage_upload(doc["id"])
        self.assertEqual(ingestion.load_uploads(), [doc])
        self.assertEqual(kb.build_vector_index([doc])[0][1], [1., 0.])
        embed.side_effect = None
        embed.return_value = [[0., 1.]]
        updated = kb.manage_upload(doc["id"])
        self.assertEqual(updated["sections"], doc["sections"])
        self.assertEqual(ingestion.load_uploads(), [updated])
        self.assertEqual(kb.build_vector_index([doc])[0][1], [0., 1.])
        self.assertEqual(embed.call_count, 3)

    @patch("kb.embed_texts", return_value=[[1., 0.]])
    def test_delete_only_selected_upload_and_its_vectors(self, embed):
        doc, _ = ingestion.ingest("a.md", b"Juniper rehearsal", kb.build_vector_index)
        kept, _ = ingestion.ingest("b.md", b"Orchid arrival", kb.build_vector_index)
        kb.manage_upload(doc["id"], delete=True)
        with self.assertRaises(KeyError):
            kb.manage_upload(doc["id"], delete=True)
        with self.assertRaises(KeyError):
            kb.manage_upload("docs/onboarding.md", delete=True)
        self.assertEqual(ingestion.load_uploads(), [kept])
        with closing(sqlite3.connect(kb.VECTOR_CACHE)) as cache:
            self.assertEqual([row[0] for row in cache.execute("SELECT key FROM embeddings")],
                             list(kb.embedding_inputs([kept])[0]))
        with closing(sqlite3.connect(":memory:")) as index:
            kb.build_index(index, ingestion.load_uploads())
            self.assertFalse(kb.search(index, "Juniper"))
            self.assertTrue(kb.search(index, "Orchid"))
        self.assertEqual(embed.call_count, 2)
        self.assertTrue(ingestion.ingest("a.md", b"New content", kb.build_vector_index)[1])

    @patch("kb.embed_texts", return_value=[[1., 0.]])
    def test_reindex_cannot_restore_deleted_upload(self, embed):
        doc, _ = ingestion.ingest("a.md", b"sample", kb.build_vector_index)
        def remove_while_embedding(texts):
            kb.manage_upload(doc["id"], delete=True)
            return [[0., 1.]]
        embed.side_effect = remove_while_embedding
        with self.assertRaises(KeyError):
            kb.manage_upload(doc["id"])
        self.assertEqual(ingestion.load_uploads(), [])
        with closing(sqlite3.connect(kb.VECTOR_CACHE)) as cache:
            self.assertEqual(cache.execute("SELECT COUNT(*) FROM embeddings").fetchone()[0], 0)

    def test_legacy_upload_uses_database_digest(self):
        doc, _ = ingestion.ingest("old.md", b"legacy", Mock())
        old = ingestion.serialize_document(doc)
        for field in ("id", "size_bytes", "indexed_at"):
            del old[field]
        with closing(sqlite3.connect(ingestion.STORE)) as db, db:
            db.execute("UPDATE documents SET document=?", (json.dumps(old),))
        self.assertEqual(ingestion.load_uploads()[0]["id"], doc["id"])
        kb.manage_upload(doc["id"], delete=True)
        self.assertEqual(ingestion.load_uploads(), [])

    def test_overlapping_chunks_have_unique_sources(self):
        text = "abc" * 1800
        parts = ingestion.extract_document("long.md", text.encode())["sections"]
        self.assertGreater(len(parts), 1)
        self.assertEqual(len({p.source for p in parts}), len(parts))
        self.assertTrue(all(len(p.passage) <= ingestion.CHUNK_SIZE for p in parts))
        rebuilt = parts[0].passage + "".join(p.passage[ingestion.OVERLAP:] for p in parts[1:])
        self.assertEqual(rebuilt, text)


if __name__ == "__main__":
    unittest.main()
