from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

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

    async def test_custom_duration_limits(self):
        # Durasi bebas dalam menit: 15 menit sampai 24 jam.
        owner = await self.register("Aston", "aston.durasi@example.com")
        headers = self.auth(owner["token"])
        for minutes, expected in ((95, 201), (15, 201), (1440, 201), (14, 422), (1441, 422)):
            response = await self.client.post(
                "/api/events",
                headers=headers,
                json={"name": f"Durasi {minutes}", "duration_minutes": minutes},
            )
            self.assertEqual(response.status_code, expected, f"{minutes} menit: {response.text}")
        event_id = (await self.client.post(
            "/api/events", headers=headers, json={"name": "Ubah durasi", "duration_minutes": 60}
        )).json()["event_id"]
        updated = await self.client.patch(f"/api/events/{event_id}", headers=headers, json={"duration_minutes": 135})
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["duration_minutes"], 135)

    async def test_cancel_rechecked_when_member_leaves(self):
        # Jika satu-satunya peserta yang tidak memilih cancel keluar, acara langsung batal.
        owner = await self.register("Org Keluar", "org.keluar@example.com")
        ani = await self.register("Ani Keluar", "ani.keluar@example.com")
        budi = await self.register("Budi Keluar", "budi.keluar@example.com")
        oh, ah, bh = self.auth(owner["token"]), self.auth(ani["token"]), self.auth(budi["token"])
        event_id = (await self.client.post("/api/events", headers=oh, json={"name": "Cek keluar", "duration_minutes": 60})).json()["event_id"]
        base = f"/api/events/{event_id}"
        for email, headers in (("ani.keluar@example.com", ah), ("budi.keluar@example.com", bh)):
            await self.client.post(base + "/invite", headers=oh, json={"email": email})
            await self.client.post(base + "/membership", headers=headers, json={"decision": "joined"})
        await self.client.post(base + "/cancel-request", headers=oh, json={"is_cancel": True})
        await self.client.post(base + "/cancel-request", headers=ah, json={"is_cancel": True})
        self.assertNotEqual((await self.client.get(base + "/cancel-status", headers=oh)).json()["status"], "cancelled")
        await self.client.post(base + "/membership", headers=bh, json={"decision": "declined"})
        self.assertEqual((await self.client.get(base + "/cancel-status", headers=oh)).json()["status"], "cancelled")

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
        self.assertNotIn("cancel_count", first)
        self.assertNotIn("total_members", first)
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

    async def test_group_chat_is_limited_to_joined_members(self):
        owner = await self.register("Chat Owner", "chat-owner@example.com")
        member = await self.register("Chat Member", "chat-member@example.com")
        outsider = await self.register("Outsider", "chat-outsider@example.com")
        oh, mh, xh = self.auth(owner["token"]), self.auth(member["token"]), self.auth(outsider["token"])
        event_id = (await self.client.post("/api/events", headers=oh, json={"name": "Chat Event"})).json()["event_id"]
        base = f"/api/events/{event_id}"
        await self.client.post(base + "/invite", headers=oh, json={"email": "chat-member@example.com"})
        self.assertEqual((await self.client.post(base + "/messages", headers=mh, json={"body": "hai"})).status_code, 403)
        await self.client.post(base + "/membership", headers=mh, json={"decision": "joined"})

        self.assertEqual((await self.client.post(base + "/messages", headers=xh, json={"body": "hai"})).status_code, 403)
        self.assertEqual((await self.client.get(base + "/messages", headers=xh)).status_code, 403)
        self.assertEqual((await self.client.post(base + "/messages", headers=mh, json={"body": "   "})).status_code, 400)
        self.assertEqual((await self.client.post(base + "/messages", headers=mh, json={"body": "x" * 1001})).status_code, 422)

        sent = await self.client.post(base + "/messages", headers=mh, json={"body": "  Jam berapa? "})
        self.assertEqual(sent.status_code, 201)
        self.assertEqual(sent.json()["body"], "Jam berapa?")
        await self.client.post(base + "/messages", headers=oh, json={"body": "Jam 7 malam"})

        as_owner = (await self.client.get(base + "/messages", headers=oh)).json()
        self.assertEqual([item["body"] for item in as_owner], ["Jam berapa?", "Jam 7 malam"])
        self.assertEqual([item["mine"] for item in as_owner], [False, True])
        later = (await self.client.get(base + f"/messages?after={as_owner[0]['message_id']}", headers=mh)).json()
        self.assertEqual([item["body"] for item in later], ["Jam 7 malam"])

        await self.client.post(base + "/membership", headers=mh, json={"decision": "declined"})
        self.assertEqual((await self.client.get(base + "/messages", headers=mh)).status_code, 403)

    async def test_chat_is_closed_after_cancellation(self):
        owner = await self.register("Solo Owner", "solo-chat@example.com")
        headers = self.auth(owner["token"])
        event_id = (await self.client.post("/api/events", headers=headers, json={"name": "Solo"})).json()["event_id"]
        base = f"/api/events/{event_id}"
        await self.client.post(base + "/cancel-request", headers=headers, json={"is_cancel": True})
        blocked = await self.client.post(base + "/messages", headers=headers, json={"body": "halo"})
        self.assertEqual(blocked.status_code, 409)

    async def test_time_poll_normalizes_options_and_collects_votes(self):
        owner = await self.register("Waktu Owner", "waktu-owner@example.com")
        member = await self.register("Waktu Member", "waktu-member@example.com")
        oh, mh = self.auth(owner["token"]), self.auth(member["token"])
        event_id = (await self.client.post("/api/events", headers=oh, json={"name": "Poll Waktu"})).json()["event_id"]
        base = f"/api/events/{event_id}"
        await self.client.post(base + "/invite", headers=oh, json={"email": "waktu-member@example.com"})
        await self.client.post(base + "/membership", headers=mh, json={"decision": "joined"})

        def poll(options, headers=oh):
            return self.client.post(base + "/polls", headers=headers, json={"title": "Pilih waktu", "poll_type": "time", "options": options})

        self.assertEqual((await poll(["2026-12-10T10:00:00", "2026-12-11T10:00:00"])).status_code, 400)
        self.assertEqual((await poll(["besok pagi", "lusa"])).status_code, 400)
        self.assertEqual((await poll(["2026-12-10T09:00:00+07:00", "2026-12-10T02:00:00Z"])).status_code, 400)
        self.assertEqual((await poll(["2026-12-10T09:00:00+07:00", "2026-12-11T09:00:00+07:00"], mh)).status_code, 403)

        created = await poll(["2026-12-12T09:00:00+07:00", "2026-12-10T09:00:00+07:00"])
        self.assertEqual(created.status_code, 201)
        polls = (await self.client.get(base + "/polls", headers=mh)).json()
        time_poll = next(item for item in polls if item["poll_type"] == "time")
        self.assertEqual([option["label"] for option in time_poll["options"]], ["2026-12-10T02:00:00+00:00", "2026-12-12T02:00:00+00:00"])
        chosen = time_poll["options"][1]["option_id"]
        voted = await self.client.post(f"/api/polls/{time_poll['poll_id']}/vote", headers=mh, json={"option_id": chosen})
        self.assertEqual(voted.status_code, 200)
        after = next(item for item in (await self.client.get(base + "/polls", headers=oh)).json() if item["poll_type"] == "time")
        self.assertEqual([option["votes"] for option in after["options"]], [0, 1])

    async def test_in_app_notifications_for_invite_chat_and_cancel(self):
        owner = await self.register("Notif Owner", "notif-owner@example.com")
        member = await self.register("Notif Member", "notif-member@example.com")
        outsider = await self.register("Notif Outsider", "notif-outsider@example.com")
        oh, mh, xh = self.auth(owner["token"]), self.auth(member["token"]), self.auth(outsider["token"])
        self.assertEqual((await self.client.get("/api/notifications")).status_code, 401)

        event_id = (await self.client.post("/api/events", headers=oh, json={"name": "Rapat Notif"})).json()["event_id"]
        base = f"/api/events/{event_id}"
        await self.client.post(base + "/invite", headers=oh, json={"email": "notif-member@example.com"})

        invited = (await self.client.get("/api/notifications", headers=mh)).json()
        self.assertEqual(invited["unread"], 1)
        self.assertEqual(invited["items"][0]["kind"], "invite")
        self.assertIn("Notif Owner", invited["items"][0]["text"])
        self.assertIn("Rapat Notif", invited["items"][0]["text"])
        self.assertEqual((await self.client.get("/api/notifications", headers=oh)).json()["unread"], 0)

        # Someone else cannot mark the member's notification as read.
        invite_id = invited["items"][0]["notification_id"]
        await self.client.post("/api/notifications/read", headers=oh, json={"ids": [invite_id]})
        self.assertEqual((await self.client.get("/api/notifications", headers=mh)).json()["unread"], 1)
        await self.client.post("/api/notifications/read", headers=mh, json={"ids": [invite_id]})
        self.assertEqual((await self.client.get("/api/notifications", headers=mh)).json()["unread"], 0)

        await self.client.post(base + "/membership", headers=mh, json={"decision": "joined"})

        # Consecutive messages merge into one notification for the other participants only.
        await self.client.post(base + "/messages", headers=mh, json={"body": "halo"})
        await self.client.post(base + "/messages", headers=mh, json={"body": "ada yang online?"})
        owner_notes = (await self.client.get("/api/notifications", headers=oh)).json()
        chat_items = [item for item in owner_notes["items"] if item["kind"] == "chat"]
        self.assertEqual(len(chat_items), 1)
        self.assertTrue(chat_items[0]["text"].startswith("2 pesan baru"))
        self.assertEqual(owner_notes["unread"], 1)
        self.assertEqual([i for i in (await self.client.get("/api/notifications", headers=mh)).json()["items"] if i["kind"] == "chat"], [])
        self.assertEqual((await self.client.get("/api/notifications", headers=xh)).json()["items"], [])

        # Opening the chat marks its notifications as read.
        await self.client.get(base + "/messages", headers=oh)
        self.assertEqual((await self.client.get("/api/notifications", headers=oh)).json()["unread"], 0)

        # Unanimous cancellation notifies everyone once and never names who voted.
        await self.client.post(base + "/cancel-request", headers=oh, json={"is_cancel": True})
        self.assertEqual([i for i in (await self.client.get("/api/notifications", headers=mh)).json()["items"] if i["kind"] == "cancelled"], [])
        await self.client.post(base + "/cancel-request", headers=mh, json={"is_cancel": True})
        for headers in (oh, mh):
            cancelled = [i for i in (await self.client.get("/api/notifications", headers=headers)).json()["items"] if i["kind"] == "cancelled"]
            self.assertEqual(len(cancelled), 1)
            self.assertIn("dibatalkan", cancelled[0]["text"])
            self.assertNotIn("Notif Owner", cancelled[0]["text"])
            self.assertNotIn("Notif Member", cancelled[0]["text"])

        await self.client.post("/api/notifications/read", headers=oh, json={})
        self.assertEqual((await self.client.get("/api/notifications", headers=oh)).json()["unread"], 0)

    async def test_invitation_lifecycle_and_closed_event(self):
        owner = await self.register('Host', 'host-lifecycle@example.com')
        guest = await self.register('Guest', 'guest-lifecycle@example.com')
        oh, gh = self.auth(owner['token']), self.auth(guest['token'])
        event = (await self.client.post('/api/events', headers=oh, json={'name':'Lifecycle'})).json()
        base = f"/api/events/{event['event_id']}"
        await self.client.post(base+'/invite',headers=oh,json={'email':guest['user']['email']})
        denied = await self.client.post(base+'/cancel-request',headers=gh,json={'is_cancel':True})
        self.assertEqual(denied.status_code,403)
        await self.client.post(base+'/membership',headers=gh,json={'decision':'joined'})
        duplicate = await self.client.post(base+'/invite',headers=oh,json={'email':guest['user']['email']})
        self.assertEqual(duplicate.status_code,409)
        invalid = await self.client.post(base+'/availability',headers=gh,json={'slot':'2026-12-04T10:00:00Z','end_slot':'2026-12-04T09:00:00Z','state':'available'})
        self.assertEqual(invalid.status_code,400)
        await self.client.post(base+'/cancel-request',headers=gh,json={'is_cancel':True})
        await self.client.post(base+'/membership',headers=gh,json={'decision':'declined'})
        counts = (await self.client.get(base+'/cancel-status',headers=oh)).json()
        self.assertNotIn('cancel_count',counts)
        self.assertNotIn('total_members',counts)
        self.assertNotEqual(counts['status'],'cancelled')
        final = await self.client.post(base+'/finalize',headers=oh,json={'final_time':'2026-12-04T09:00:00Z','final_location':'Kampus','final_activity':'Demo'})
        self.assertEqual(final.status_code,200)
        edit = await self.client.patch(base,headers=oh,json={'name':'Changed'})
        self.assertEqual(edit.status_code,409)

    async def test_availability_crud_and_candidate_invalidation(self):
        user = await self.register('Intervals', 'intervals@example.com')
        headers = self.auth(user['token'])
        event = (await self.client.post('/api/events',headers=headers,json={'name':'Interval meeting','duration_minutes':60})).json()
        base = f"/api/events/{event['event_id']}"
        await self.client.post(base+'/availability',headers=headers,json={'slot':'2026-12-04T09:00:00Z','end_slot':'2026-12-04T11:00:00Z','state':'available'})
        result = await self.client.post(base+'/recommendations',headers=headers)
        self.assertEqual(len(result.json()['recommendations']),5)
        await self.client.patch(base,headers=headers,json={'duration_minutes':120})
        self.assertEqual((await self.client.get(base+'/recommendations',headers=headers)).json(),[])
        rows = (await self.client.get(base+'/availability',headers=headers)).json()
        deleted = await self.client.delete(base+'/availability/'+rows[0]['availability_id'],headers=headers)
        self.assertEqual(deleted.status_code,204)

    async def test_poll_validation_vote_change_and_finalization(self):
        host = await self.register('Poll Host', 'poll-host@example.com')
        headers = self.auth(host['token'])
        event = (await self.client.post('/api/events',headers=headers,json={'name':'Polling lifecycle'})).json()
        base = f"/api/events/{event['event_id']}"
        invalid = await self.client.post(base+'/polls',headers=headers,json={'title':'Lokasi','poll_type':'location','options':['Kampus']})
        self.assertEqual(invalid.status_code,422)
        poll = (await self.client.post(base+'/polls',headers=headers,json={'title':'Lokasi','poll_type':'location','options':['Kampus','Kafe']})).json()
        options = (await self.client.get(base+'/polls',headers=headers)).json()[0]['options']
        for option in options:
            response = await self.client.post(f"/api/polls/{poll['poll_id']}/vote",headers=headers,json={'option_id':option['option_id']})
            self.assertEqual(response.status_code,200)
        result = (await self.client.get(base+'/polls',headers=headers)).json()[0]
        self.assertEqual(sum(option['votes'] for option in result['options']),1)
        await self.client.post(base+'/finalize',headers=headers,json={'final_time':'2026-12-04T09:00:00Z','final_location':'Kampus','final_activity':'Demo'})
        closed = await self.client.post(f"/api/polls/{poll['poll_id']}/vote",headers=headers,json={'option_id':options[0]['option_id']})
        self.assertEqual(closed.status_code,409)
        cancellation = await self.client.post(base+'/cancel-request',headers=headers,json={'is_cancel':True})
        self.assertEqual(cancellation.json()['status'],'cancelled')

    async def test_place_suggestions_selection_and_refresh(self):
        owner = await self.register('Place Owner', 'place-owner@example.com')
        guest = await self.register('Place Guest', 'place-guest@example.com')
        oh, gh = self.auth(owner['token']), self.auth(guest['token'])
        event = (await self.client.post('/api/events', headers=oh, json={'name':'Diskusi tugas', 'description':'Presentasi kelompok'})).json()
        base = f"/api/events/{event['event_id']}"
        places = [
            {'osm_id': f'node/{number}', 'name': f'Tempat {number}', 'address':'Sleman',
             'category':'cafe', 'map_url':f'https://www.openstreetmap.org/node/{number}'}
            for number in range(1, 8)
        ]
        with patch('app.main.search_places', new_callable=AsyncMock, return_value=places), \
             patch('app.main.rank_places', return_value=places):
            denied = await self.client.post(base+'/place-suggestions', headers=gh, json={'area':'Sleman'})
            self.assertEqual(denied.status_code, 403)
            first = await self.client.post(base+'/place-suggestions', headers=oh, json={'area':'Sleman'})
            self.assertEqual(len(first.json()['suggestions']), 5)
            seen = [place['osm_id'] for place in first.json()['suggestions']]
            second = await self.client.post(base+'/place-suggestions', headers=oh, json={'area':'Sleman','seen_ids':seen})
            self.assertEqual([place['osm_id'] for place in second.json()['suggestions']], ['node/6','node/7'])
            chosen = await self.client.post(base+'/selected-place', headers=oh, json={'area':'Sleman','osm_id':'node/2'})
            self.assertEqual(chosen.status_code, 200, chosen.text)
            self.assertEqual((await self.client.get(base+'/selected-place', headers=oh)).json()['name'], 'Tempat 2')
            forged = await self.client.post(base+'/selected-place', headers=oh, json={'area':'Sleman','osm_id':'node/99'})
            self.assertEqual(forged.status_code, 400)


if __name__ == "__main__":
    unittest.main()

