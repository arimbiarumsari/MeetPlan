"""Small, local multilingual model plus user-triggered OpenStreetMap lookups."""

from __future__ import annotations

import asyncio
import math
import os
import time
from functools import lru_cache

import httpx


MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
USER_AGENT = "MeetPlan/1.0 (https://github.com/arimbiarumsari/MeetPlan)"
NOMINATIM = "https://nominatim.openstreetmap.org/search"
PHOTON = "https://photon.komoot.io/api/"

CATEGORIES = {
    "cafe": ("kafe yang cocok untuk diskusi santai dan bertemu teman", "Kafe untuk diskusi santai"),
    "restaurant": ("restoran untuk makan bersama dan pertemuan sosial", "Restoran untuk makan bersama"),
    "library": ("perpustakaan tenang untuk belajar dan diskusi akademik", "Perpustakaan untuk belajar"),
    "community_centre": ("balai pertemuan komunitas untuk rapat kelompok", "Ruang pertemuan komunitas"),
    "coworking_space": ("ruang kerja bersama untuk rapat, presentasi, dan kerja tim", "Ruang kerja bersama"),
    "university": ("kampus atau universitas untuk diskusi akademik dan tugas kelompok", "Lingkungan kampus"),
    "conference_centre": ("gedung konferensi untuk presentasi dan rapat formal", "Tempat pertemuan formal"),
    "park": ("taman untuk kegiatan santai dan berkumpul di luar ruangan", "Taman untuk kegiatan luar ruangan"),
}

MAX_DISTANCE_KM = 10
_area_cache: dict[str, tuple[float, list[dict]]] = {}
_geo_lock = asyncio.Lock()
_last_geo_call = 0.0


@lru_cache(maxsize=1)
def _model():
    from fastembed import TextEmbedding

    return TextEmbedding(model_name=MODEL_NAME, cache_dir=os.getenv("MEETPLAN_MODEL_CACHE", "/app/model_cache"))


def category_scores(agenda: str) -> dict[str, float]:
    """Use local sentence embeddings to match an agenda to venue types."""
    import numpy as np

    texts = [agenda, *(item[0] for item in CATEGORIES.values())]
    vectors = list(_model().embed(texts))
    agenda_vector = vectors[0]
    scores = {}
    for category, vector in zip(CATEGORIES, vectors[1:]):
        denominator = float(np.linalg.norm(agenda_vector) * np.linalg.norm(vector))
        scores[category] = float(np.dot(agenda_vector, vector) / denominator) if denominator else 0.0
    return scores


def rank_places(agenda: str, places: list[dict]) -> list[dict]:
    """Urutkan berdasarkan kecocokan kategori (60%) dan kedekatan ke pusat area (40%)."""
    scores = category_scores(agenda)
    low, high = min(scores.values()), max(scores.values())
    spread = high - low
    result = []
    for place in places:
        category = place["category"]
        # Jika semua kategori hampir sama cocok (deskripsi kosong atau umum), jarak yang menentukan.
        relevance = (scores[category] - low) / spread if spread > 0.02 else 0.0
        distance = place.get("distance_km")
        closeness = 0.5 if distance is None else 1 - min(distance, MAX_DISTANCE_KM) / MAX_DISTANCE_KM
        result.append({**place, "reason": CATEGORIES[category][1], "score": round(scores[category], 3),
                       "rank_score": round(0.6 * relevance + 0.4 * closeness, 4)})
    ordered = sorted(result, key=lambda item: (-item["rank_score"], item["name"].casefold()))
    diverse, overflow, counts = [], [], {}
    for item in ordered:
        count = counts.get(item["category"], 0)
        (diverse if count < 2 else overflow).append(item)
        counts[item["category"]] = count + 1
    return diverse + overflow


async def _geocode(area: str, client: httpx.AsyncClient) -> tuple[float, float]:
    global _last_geo_call
    async with _geo_lock:
        delay = 1.1 - (time.monotonic() - _last_geo_call)
        if delay > 0:
            await asyncio.sleep(delay)
        _last_geo_call = time.monotonic()
        response = await client.get(NOMINATIM, params={"q": area, "format": "jsonv2", "limit": 1})
    response.raise_for_status()
    results = response.json()
    if not results:
        raise ValueError("Area tidak ditemukan. Coba nama kota yang lebih spesifik.")
    return float(results[0]["lat"]), float(results[0]["lon"])


async def search_places(area: str, agenda: str) -> list[dict]:
    """Cache small, user-requested searches to protect free public services."""
    scores = category_scores(agenda)
    ranked_categories = sorted(scores, key=scores.get, reverse=True)
    key = area.strip().casefold() + ":" + ",".join(ranked_categories)
    cached = _area_cache.get(key)
    if cached and cached[0] > time.monotonic():
        return cached[1]
    async with httpx.AsyncClient(timeout=35, headers={"User-Agent": USER_AGENT}) as client:
        latitude, longitude = await _geocode(area, client)
        features = []
        for category in ranked_categories[:6]:
            tag = "osm." + ("office.coworking" if category == "coworking_space" else "leisure.park" if category == "park" else f"amenity.{category}")
            try:
                response = await client.get(PHOTON, params={"include": tag, "lat": latitude, "lon": longitude, "limit": 30})
                response.raise_for_status()
                features.extend(response.json().get("features", []))
            except httpx.HTTPError:
                continue
            if len(features) >= 75:
                break
        if not features:
            raise httpx.ReadTimeout("Tidak ada respons dari layanan tempat")
    places = []
    seen_ids = set()
    for element in features:
        tags = element.get("properties", {})
        name = tags.get("name")
        if not name or len(name) > 150:
            continue
        category = tags.get("osm_value")
        if tags.get("osm_key") == "office" and category == "coworking":
            category = "coworking_space"
        if category not in CATEGORIES:
            continue
        coordinates = element.get("geometry", {}).get("coordinates", [])
        if len(coordinates) != 2:
            continue
        lat2, lon2 = math.radians(coordinates[1]), math.radians(coordinates[0])
        lat1, lon1 = math.radians(latitude), math.radians(longitude)
        distance = 6371 * 2 * math.asin(min(1, math.sqrt(math.sin((lat2-lat1)/2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin((lon2-lon1)/2)**2)))
        if distance > MAX_DISTANCE_KM:
            continue
        osm_type = {"N":"node", "W":"way", "R":"relation"}.get(tags.get("osm_type"))
        if not osm_type or not tags.get("osm_id"):
            continue
        osm_id = f'{osm_type}/{tags["osm_id"]}'
        if osm_id in seen_ids:
            continue
        seen_ids.add(osm_id)
        address = ", ".join(part for part in [tags.get("street"), tags.get("housenumber"), tags.get("city") or tags.get("county")] if part)
        places.append({"osm_id": osm_id, "name": name, "address": address or area, "category": category,
                       "distance_km": round(distance, 1), "map_url": f"https://www.openstreetmap.org/{osm_id}"})
    _area_cache[key] = (time.monotonic() + 600, places)
    return places
