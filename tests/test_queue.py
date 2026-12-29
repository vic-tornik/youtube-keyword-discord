import unittest
from unittest.mock import patch

import main


class QueueDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.original_settings = dict(main.SETTINGS)
        self.original_seen = set(main.seen)
        main.SETTINGS.update({
            "max_search_pages_per_keyword": 2,
            "max_candidates_per_keyword": 20,
            "max_queue_items_per_keyword": 10,
            "page_delay_seconds": 0,
        })
        main.seen.clear()

    def tearDown(self):
        main.SETTINGS.clear()
        main.SETTINGS.update(self.original_settings)
        main.seen.clear()
        main.seen.update(self.original_seen)

    @staticmethod
    def video(video_id, published_at):
        return {
            "id": video_id,
            "title": video_id,
            "link": f"https://www.youtube.com/watch?v={video_id}",
            "author": "test",
            "published": "2026-12-29 00:00 UTC",
            "published_at": published_at,
            "summary": "",
        }

    def counters(self):
        return {
            "pages_fetched": 0,
            "candidates_scanned": 0,
            "duplicates": 0,
            "filtered": 0,
            "search_errors": 0,
            "delivery_errors": 0,
            "missing": 0,
            "keyword_index": 0,
        }

    def test_appends_newest_first_without_reordering_existing_backlog(self):
        main.seen.add("already-delivered")
        existing = self.video("existing-pending", 10)
        results = [
            self.video("older-new-result", 100),
            self.video("newest-result", 300),
            self.video("already-delivered", 400),
            self.video("already-pending", 500),
        ]
        queue = [existing]
        queued_ids = {"already-pending"}
        item = {"include_terms": [], "exclude_terms": []}

        with patch.object(main, "search_page", side_effect=[results, []]), patch.object(main.time, "sleep"):
            main.discover_for_keyword(item, "Example", ["https://instance.test"], queue, queued_ids, self.counters())

        self.assertEqual(
            [entry["id"] for entry in queue],
            ["existing-pending", "newest-result", "older-new-result"],
        )

    def test_queue_capacity_never_discards_existing_pending_items(self):
        existing = [self.video("pending-a", 1), self.video("pending-b", 2)]
        queue = list(existing)
        results = [self.video("new-a", 300), self.video("new-b", 200)]
        main.SETTINGS["max_queue_items_per_keyword"] = 3

        with patch.object(main, "search_page", side_effect=[results, []]), patch.object(main.time, "sleep"):
            main.discover_for_keyword(
                {"include_terms": [], "exclude_terms": []},
                "Example",
                ["https://instance.test"],
                queue,
                {"pending-a", "pending-b"},
                self.counters(),
            )

        self.assertEqual([entry["id"] for entry in queue], ["pending-a", "pending-b", "new-a"])


if __name__ == "__main__":
    unittest.main()
