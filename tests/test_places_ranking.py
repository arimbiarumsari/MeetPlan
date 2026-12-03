import unittest
from unittest.mock import patch

from app.places import rank_places


def place(name, category, distance):
    return {"osm_id": f"node/{name}", "name": name, "address": "Sleman", "category": category,
            "distance_km": distance, "map_url": "https://www.openstreetmap.org/"}


SCORES = {"cafe": 0.30, "library": 0.60, "restaurant": 0.20, "park": 0.10}


class RankPlacesTest(unittest.TestCase):
    def test_nearer_place_wins_within_same_category(self):
        with patch("app.places.category_scores", return_value=SCORES):
            ranked = rank_places("diskusi", [place("Alpha", "cafe", 9.0), place("Zeta", "cafe", 0.2)])
        self.assertEqual([item["name"] for item in ranked], ["Zeta", "Alpha"])

    def test_better_category_beats_slightly_closer_place(self):
        with patch("app.places.category_scores", return_value=SCORES):
            ranked = rank_places("belajar", [place("Kafe", "cafe", 0.5), place("Perpus", "library", 4.0)])
        self.assertEqual(ranked[0]["name"], "Perpus")

    def test_distance_decides_when_agenda_is_vague(self):
        flat = {key: 0.40 for key in SCORES}
        with patch("app.places.category_scores", return_value=flat):
            ranked = rank_places("", [place("Jauh", "library", 8.0), place("Dekat", "park", 0.3)])
        self.assertEqual(ranked[0]["name"], "Dekat")


if __name__ == "__main__":
    unittest.main()
