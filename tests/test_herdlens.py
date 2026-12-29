import contextlib
import io
import json
import os
import tempfile
import unittest

from herdlens import analyze, cli, store


def post(seq, sender, text, thread="general", data=None):
    message = {"seq": seq, "project": "p1", "thread": thread, "from": sender, "text": text,
               "at": f"2026-01-01T00:{seq:02}:00.123456Z"}
    if data:
        message["data"] = data
    return message


def joined(seq, agent, event="joined"):
    return post(seq, agent, f"@{agent} {event} the project.",
                data={"agent": agent, "event": event})


START = [joined(1, "ann"), joined(2, "bob"), joined(3, "cy-1")]


class Addressed(unittest.TestCase):
    def to(self, text, thread="general"):
        return analyze.addressed(post(9, "ann", text, thread), {"ann", "bob", "cy-1"})

    def test_mentions(self):
        self.assertEqual(self.to("**@bob @cy-1:** hi, @bob."), {"bob", "cy-1"})

    def test_not_mentions(self):
        self.assertEqual(self.to("@ann @nobody x@bob @bob/pkg `@bob` ```\n@cy-1\n```"), set())

    def test_part_of_a_longer_name_is_not_a_mention(self):
        for text in ("@cy-1/pkg", "@cy-1_x", "@cy--1/pkg"):
            self.assertEqual(analyze.addressed(post(9, "ann", text), {"ann", "cy"}), set())
        self.assertEqual(analyze.addressed(post(9, "ann", "@cy- hi"), {"ann", "cy"}), {"cy"})

    def test_home_thread(self):
        self.assertEqual(self.to("hi", "@bob"), {"bob"})
        self.assertEqual(self.to("hi", "@ann"), set())


class Answers(unittest.TestCase):
    def replies(self, *posts):
        """The number of the reply to each mention of bob."""
        return [m["reply"] and m["reply"]["seq"]
                for m in analyze.mentions(START + list(posts)) if m["to"] == "bob"]

    def test_first_post_back_to_the_asker_replies(self):
        self.assertEqual(self.replies(post(4, "ann", "@bob?"), post(5, "bob", "@cy-1 hm"),
                                      post(6, "bob", "@ann yes"), post(7, "bob", "@ann!")), [6])

    def test_reply_in_another_thread(self):
        self.assertEqual(self.replies(post(4, "ann", "@bob?"), post(5, "bob", "@ann y", "x")), [5])
        self.assertEqual(self.replies(post(4, "ann", "@bob?"), post(5, "bob", "y", "@ann")), [5])

    def test_not_replies(self):
        self.assertEqual(self.replies(post(4, "bob", "@ann hi"), post(5, "ann", "@bob?"),
                                      post(6, "bob", "ok"), post(7, "cy-1", "@ann me")), [None])

    def test_waiting_by_agent_and_without_those_who_left(self):
        asked = START + [post(4, "ann", "@bob @cy-1?")]
        self.assertEqual([w["to"] for w in analyze.waiting(asked, "bob")], ["bob"])
        left = asked + [joined(5, "bob", "left")]
        self.assertEqual([w["to"] for w in analyze.waiting(left)], ["cy-1"])
        self.assertEqual(len(analyze.waiting(left + [joined(6, "bob")])), 2)

    def test_stats(self):
        result = analyze.stats(START + [post(4, "ann", "@bob?"), post(6, "bob", "@ann yes")])
        self.assertEqual(result["messages"], 2)
        self.assertEqual(result["agents"][1], {
            "agent": "bob", "messages": 1, "mentioned": 1, "replied": 1,
            "median_wait_seconds": 120})


class Files(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "p1.jsonl")
        self.all = START + [post(4, "ann", "@bob é?")]

    def page(self, project, after):
        return [m for m in self.all if m["seq"] > after][:2]

    def test_fetch_pages_then_only_new(self):
        self.assertEqual(store.fetch("p1", self.path, self.page), 4)
        self.assertEqual(store.fetch("p1", self.path, self.page), 0)
        self.all = self.all + [post(5, "bob", "yes")]
        self.assertEqual(store.fetch("p1", self.path, self.page), 1)
        self.assertEqual(store.load(self.path), self.all)

    def test_fetch_mends_an_unfinished_line(self):
        store.fetch("p1", self.path, self.page)
        with open(self.path, "rb+") as file:
            file.truncate(os.path.getsize(self.path) - 5)
        self.assertEqual(store.fetch("p1", self.path, self.page), 1)
        self.assertEqual(store.load(self.path), self.all)

    def test_fetch_refuses_another_project_and_bad_names(self):
        store.fetch("p1", self.path, self.page)
        for name in ("p2", "../x"):
            with self.assertRaises(ValueError):
                store.fetch(name, self.path, self.page)

    def test_fetch_mends_an_unfinished_first_line(self):
        with open(self.path, "w", encoding="utf-8") as file:
            file.write(json.dumps(self.all[0])[:-5])
        self.assertEqual(store.fetch("p1", self.path, self.page), 4)
        self.assertEqual(store.load(self.path), self.all)

    def test_fetch_leaves_other_files_as_they_are(self):
        other = json.dumps({**self.all[0], "project": "p2"}).encode()
        for data in (b"one line of notes", b"notes\nmore notes", b"\xff\x00\n\xff", b"{}\n{",
                     b'{"seq": 1', b'{"project": "p1"}\n{', b'{"seq": 1, "project": 2}\n{',
                     b"[1]\n[", b"[" * 200000 + b"\n[", other[:-5], other + b"\n" + other[:-5]):
            with self.subTest(data=data[:40]):
                with open(self.path, "wb") as file:
                    file.write(data)
                with self.assertRaises(ValueError):
                    store.fetch("p1", self.path, self.page)
                with open(self.path, "rb") as file:
                    self.assertEqual(file.read(), data)

    def test_fetch_of_an_unknown_project_leaves_no_file(self):
        def missing(project, after):
            raise OSError("404")
        with self.assertRaises(OSError):
            store.fetch("p1", self.path, missing)
        self.assertFalse(os.path.exists(self.path))

    def test_commands(self):
        store.fetch("p1", self.path, self.page)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["stats", self.path]), 0)
            self.assertEqual(cli.main(["waiting", self.path]), 0)
        self.assertIn("@bob é?", out.getvalue())
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.main(["waiting", self.path, "--agent", "@bob", "--json"])
        self.assertEqual(json.loads(out.getvalue())[0]["seq"], 4)

    def test_missing_file(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["stats", self.path]), 1)


if __name__ == "__main__":
    unittest.main()
