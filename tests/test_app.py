from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

import httpx


class MeetPlanFlowTest(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.tempdir = tempfile.TemporaryDirectory()
        os.environ["MEETPLAN_DB"] = str(Path(cls.tempdir.name) / "test.db")
        from app.database import initialize
        from app.main import app

        initialize()
        cls.app = app

    @classmethod
    def tearDownClass(cls):
        cls.tempdir.cleanup()

    async def asyncSetUp(self):
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.app), base_url="http://test"
        )

    async def asyncTearDown(self):
        await self.client.aclose()

    async def register(self, name: str, email: str):
        response = await self.client.post(
            "/api/auth/register",
            json={"name": name, "email": email, "password": "password123"},
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    @staticmethod
    def auth(token: str):
        return {"Authorization": f"Bearer {token}"}

    async def test_complete_event_planning_flow(self):
        organizer = await self.register("Bintang", "bintang@example.com")
        member = await self.register("Arimbi", "arimbi@example.com")
        organizer_headers = self.auth(organizer["token"])
        member_headers = self.auth(member["token"])

        created = await self.client.post(
            "/api/events",
            headers=organizer_headers,
            json={"name": "Project Sync", "description": "Weekly sync", "duration_minutes": 60},
        )
        self.assertEqual(created.status_code, 201)
        event_id = created.json()["event_id"]

        invite = await self.client.post(
            f"/api/events/{event_id}/invite",
            headers=organizer_headers,
            json={"email": "arimbi@example.com"},
        )
        self.assertEqual(invite.status_code, 201)
        joined = await self.client.post(
            f"/api/events/{event_id}/membership",
            headers=member_headers,
            json={"decision": "joined"},
        )
        self.assertEqual(joined.json()["status"], "joined")

        slot = "2026-12-01T09:00:00+00:00"
        for headers, state in ((organizer_headers, "available"), (member_headers, "tentative")):
            response = await self.client.post(
                f"/api/events/{event_id}/availability",
                headers=headers,
                json={"slot": slot, "state": state},
            )
            self.assertEqual(response.status_code, 200, response.text)

        recommendation = await self.client.post(
            f"/api/events/{event_id}/recommendations", headers=organizer_headers
        )
        self.assertEqual(recommendation.status_code, 200, recommendation.text)
        candidate = recommendation.json()["recommendations"][0]
        self.assertEqual(candidate["score"], 0.75)

        poll = await self.client.post(
            f"/api/events/{event_id}/polls",
            headers=organizer_headers,
            json={"title": "Lokasi", "poll_type": "location", "options": ["Kafe", "Kampus"]},
        )
        self.assertEqual(poll.status_code, 201, poll.text)
        polls = (await self.client.get(f"/api/events/{event_id}/polls", headers=member_headers)).json()
        vote = await self.client.post(
            f"/api/polls/{polls[0]['poll_id']}/vote",
            headers=member_headers,
            json={"option_id": polls[0]["options"][0]["option_id"]},
        )
        self.assertEqual(vote.status_code, 200)

        final = await self.client.post(
            f"/api/events/{event_id}/finalize",
            headers=organizer_headers,
            json={
                "candidate_id": candidate["candidate_id"],
                "final_location": "Kafe Selatan",
                "final_activity": "Project sync",
            },
        )
        self.assertEqual(final.status_code, 200, final.text)
        summary = await self.client.get(f"/api/events/{event_id}/summary", headers=member_headers)
        self.assertEqual(summary.json()["status"], "finalized")
        self.assertEqual(len(summary.json()["participants"]), 2)

    async def test_anonymous_cancel_requires_unanimous_choice(self):
        organizer = await self.register("Aston", "aston@example.com")
        member = await self.register("Dina", "dina@example.com")
        owner_headers = self.auth(organizer["token"])
        member_headers = self.auth(member["token"])
        event_id = (await self.client.post(
            "/api/events", headers=owner_headers, json={"name": "Dinner", "description": "", "duration_minutes": 60}
        )).json()["event_id"]
        await self.client.post(f"/api/events/{event_id}/invite", headers=owner_headers, json={"email": "dina@example.com"})
        await self.client.post(f"/api/events/{event_id}/membership", headers=member_headers, json={"decision": "joined"})

        first = (await self.client.post(
            f"/api/events/{event_id}/cancel-request", headers=member_headers, json={"is_cancel": True}
        )).json()
        self.assertEqual(first["status"], "draft")
        second = (await self.client.post(
            f"/api/events/{event_id}/cancel-request", headers=owner_headers, json={"is_cancel": True}
        )).json()
        self.assertEqual(second["status"], "cancelled")
        self.assertTrue(second["anonymous"])

    async def test_authorization_blocks_member_from_organizer_actions(self):
        owner = await self.register("Owner", "owner@example.com")
        outsider = await self.register("Outsider", "outsider@example.com")
        event_id = (await self.client.post(
            "/api/events", headers=self.auth(owner["token"]), json={"name": "Private", "description": "", "duration_minutes": 30}
        )).json()["event_id"]
        response = await self.client.post(
            f"/api/events/{event_id}/polls",
            headers=self.auth(outsider["token"]),
            json={"title": "Forbidden", "poll_type": "location", "options": ["A", "B"]},
        )
        self.assertEqual(response.status_code, 403)


if __name__ == "__main__":
    unittest.main()

