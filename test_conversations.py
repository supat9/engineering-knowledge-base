"""Offline tests for chat persistence, retrieval context and isolation."""

from http.server import ThreadingHTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import conversations as chats
from ingestion import Section
import web


class ChatTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        redirect = patch.object(chats, "STORE", Path(folder.name) / "test.sqlite3")
        redirect.start()
        self.addCleanup(redirect.stop)
        self.source = Section("uploads/team.md#section-1", "Schedule", "Friday at 15:30")
        self.doc = {"id": "abc", "path": "uploads/team.md", "title": "team.md", "sections": [self.source]}

    def save(self, chat=None, previous=None, question="วันไหน", scope=None):
        return chats.save_turn(chat, previous, question, "วันศุกร์", "semantic", scope,
                               [self.source], [self.doc])

    def test_reopen_and_delete_only_one_chat(self):
        first, turn = self.save()
        other, _ = self.save(question="Another question")
        self.save(first, turn, "แล้วกี่โมง")
        self.assertEqual([row["id"] for row in chats.list_chats()], [first, other])
        turns = chats.read_turns(first, [self.doc])
        self.assertEqual([t["question"] for t in turns], ["วันไหน", "แล้วกี่โมง"])
        self.assertEqual(turns[0]["citations"][0]["passage"], self.source.passage)
        chats.delete_chat(first)
        with self.assertRaises(KeyError):
            chats.read_turns(first, [self.doc])
        self.assertEqual(chats.list_chats()[0]["id"], other)

    def test_changed_or_deleted_sources_do_not_feed_memory(self):
        chat, _ = self.save()
        for library in ([], [dict(self.doc, id="different")],
                        [dict(self.doc, sections=[Section(self.source.source, "Schedule", "Sunday")])]):
            turns = chats.read_turns(chat, library)
            self.assertEqual(turns[0]["citations"], [{"unavailable": True}])
            self.assertEqual(chats.memory_for(turns, None), [])
            self.assertEqual(turns[0]["answer"], "วันศุกร์")

    def test_bounded_memory_stops_at_scope_changes(self):
        chat, last = None, None
        for number in range(7):
            chat, last = self.save(chat, last, str(number))
        turns = chats.read_turns(chat, [self.doc], recent=True)
        self.assertEqual([item["question"] for item in chats.memory_for(turns, None)], ["3", "4", "5", "6"])
        scope = chats.scope_for(self.doc)
        self.assertFalse(chats.memory_for(turns, scope))
        self.save(chat, last, "Scoped question", scope)
        turns = chats.read_turns(chat, [self.doc])
        self.assertEqual(len(chats.memory_for(turns, scope)), 1)
        self.assertFalse(chats.memory_for(turns, None))

    def test_stale_requests_cannot_overwrite_or_recreate_chat(self):
        chat, last = self.save()
        self.save(chat, last)
        with self.assertRaises(chats.ChatChanged):
            self.save(chat, last)
        chats.delete_chat(chat)
        with self.assertRaises(chats.ChatChanged):
            self.save(chat, last)

    def test_api_resolves_followup_before_search_and_saves_original(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), web.KnowledgeBaseHandler)
        self.addCleanup(server.server_close)
        Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)

        def call(path, payload=None, method=None):
            data = json.dumps(payload).encode() if payload else None
            request = Request(f"http://127.0.0.1:{server.server_port}/api/" + path,
                              data=data, method=method,
                              headers={"Content-Type": "application/json", "X-KB-Action": "delete-chat"})
            with urlopen(request, timeout=5) as response:
                return json.load(response)

        with patch.object(web, "load_handbook", return_value=[self.doc]), \
                patch.object(web, "request_answer", return_value='{"question":"What time on Friday?"}') as rewrite, \
                patch.object(web, "generate_answer", return_value=("Friday", [self.source])) as answer:
            first = call("chat", {"search_mode": "keyword", "question": "Friday schedule?"})
            rewrite.assert_not_called()
            thread = first["chat_id"]
            followup = {"search_mode": "keyword", "question": "What time?", "chat_id": thread,
                        "previous_turn": first["turn_id"]}
            call("chat", followup)
            self.assertEqual(json.loads(rewrite.call_args.args[3])["history"][0]["answer"], "Friday")
            self.assertEqual(answer.call_args.args[0], "What time on Friday?")
            self.assertEqual(call("chats/" + thread)["turns"][1]["question"], "What time?")
            with self.assertRaises(HTTPError) as stale:
                call("chat", followup)
            self.assertEqual(stale.exception.code, 409)
            stale.exception.close()
            call("chat", {"search_mode": "keyword", "question": "Friday schedule?"})
            self.assertEqual(rewrite.call_count, 1)
            call("chats/" + thread, method="DELETE")
            self.assertEqual(len(call("chats")), 1)


if __name__ == "__main__":
    unittest.main()
