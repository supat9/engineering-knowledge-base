"""Offline tests for Thai keyword search and the retrieval benchmark."""

from contextlib import closing
from http.server import ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.request import Request, urlopen

import benchmark
import conversations
from ingestion import Section
import kb
import web


LEAVE = Section("th#1", "การลา", "พนักงานลาพักร้อนได้ปีละสิบวัน โดยแจ้งหัวหน้าล่วงหน้า")
WATER = Section("th#2", "น้ำดื่ม", "เปลี่ยนไส้กรองน้ำทุกหกเดือนที่ชั้น 4")
CAFE = Section("en#1", "Café", "The café opens at 08:00 and serves breakfast.")
LIBRARY = [{"path": "mixed", "title": "Mixed", "sections": [LEAVE, WATER, CAFE]}]


class ThaiSearchTests(unittest.TestCase):
    def search(self, question):
        with closing(sqlite3.connect(":memory:")) as index:
            kb.build_index(index, LIBRARY)
            return kb.search(index, question)

    def test_unspaced_thai_question_finds_thai_passage(self):
        self.assertEqual(self.search("ลาพักร้อนได้กี่วัน")[0], LEAVE)
        self.assertEqual(self.search("ต้องเปลี่ยนไส้กรองเมื่อไหร่")[0], WATER)

    def test_results_keep_the_original_text(self):
        self.assertEqual(self.search("ไส้กรอง"), [WATER])

    def test_tone_marks_distinguish_words(self):
        self.assertEqual(self.search("ไส้"), [WATER])
        self.assertFalse(self.search("ไส"))

    def test_missing_tone_mark_still_matches_the_rest_of_the_word(self):
        self.assertEqual(self.search("ไสกรอง"), [WATER])

    def test_split_sara_am_from_pdf_text_matches(self):
        self.assertEqual(kb.searchable_text("น\u0e4d\u0e49\u0e32"), kb.searchable_text("น้ำ"))
        self.assertEqual(self.search("กรองน\u0e4d\u0e49\u0e32")[0], WATER)

    def test_english_and_accented_words(self):
        self.assertEqual(self.search("When does the café open?"), [CAFE])
        self.assertFalse(self.search("What is the?"))

    def test_symbols_and_longest_question_are_valid_queries(self):
        self.assertFalse(self.search('฿ " * ( OR'))
        letters = [chr(code) for code in range(0x0E01, 0x0E2F)]
        long_question = "".join(a + b for a in letters for b in letters)[:2000]
        self.search(long_question)

    def test_web_keyword_search_uses_thai_and_translation(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        server = ThreadingHTTPServer(("127.0.0.1", 0), web.KnowledgeBaseHandler)
        self.addCleanup(server.server_close)
        Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)

        with patch.object(conversations, "STORE", Path(folder.name) / "chats.sqlite3"), \
                patch.object(web, "load_handbook", return_value=LIBRARY), \
                patch.object(web, "request_answer", return_value='{"query":"breakfast"}'), \
                patch.object(web, "generate_answer", return_value=("", [])) as answer:
            body = json.dumps({"search_mode": "keyword", "question": "ลาพักร้อนได้กี่วัน"}).encode()
            request = Request(f"http://127.0.0.1:{server.server_port}/api/chat", data=body,
                              headers={"Content-Type": "application/json"})
            with urlopen(request, timeout=5):
                pass
        self.assertEqual(set(answer.call_args.args[1]), {LEAVE, CAFE})


class BenchmarkTests(unittest.TestCase):
    def test_splits_by_article_and_labels_every_chunk(self):
        def article(text, question):
            return {"paragraphs": [{"context": text, "qas": [{"question": question}]}]}

        documents, cases = benchmark.load([article("a " * 1500, "A?"), article("b", "B?")], "en")
        self.assertEqual(cases, [("dev", "A?", "1"), ("test", "B?", "2")])
        sections = documents[0]["sections"]
        self.assertEqual([s.source for s in sections], ["1#1", "1#2", "2#1"])
        self.assertEqual(benchmark.first_hit([sections[2], sections[1]], "1"), 2)
        self.assertIsNone(benchmark.first_hit([sections[2]], "1"))

    def test_corrupt_download_is_rejected(self):
        with TemporaryDirectory() as folder:
            with patch.object(benchmark, "DATASET", Path(folder)), \
                    patch("benchmark.urlopen", return_value=BytesIO(b"bad data")):
                with self.assertRaisesRegex(RuntimeError, "verification"):
                    benchmark.fetch("th")
            self.assertEqual(list(Path(folder).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
