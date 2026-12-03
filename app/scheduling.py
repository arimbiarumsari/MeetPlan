"""Duration-aware rule-based scheduling on UTC intervals."""
from datetime import datetime, timedelta, timezone
from services.scheduler.recommender import ParticipantAvailability, rank_meeting_slots


def utc(value):
    parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
    if parsed.tzinfo is None:
        raise ValueError('Waktu harus menyertakan zona waktu')
    return parsed.astimezone(timezone.utc).replace(second=0, microsecond=0)


def rank_intervals(user_ids, entries, duration_minutes):
    duration = timedelta(minutes=duration_minutes)
    windows = {uid: [] for uid in user_ids}
    candidates = set()
    for row in entries:
        if row['user_id'] not in windows:
            continue
        start = utc(row['slot'])
        # Legacy single-slot records represent one meeting-length window.
        end = utc(row['end_slot']) if row['end_slot'] else start + duration
        windows[row['user_id']].append((start, end, row['state']))
        if row['state'] != 'busy':
            point = start
            while point < end and len(candidates) < 10000:
                candidates.add(point)
                point += timedelta(minutes=15)

    participants = []
    for uid, intervals in windows.items():
        slots = {}
        for start in sorted(candidates):
            end = start + duration
            relevant = [(a,b,s) for a,b,s in intervals if a < end and b > start]
            key = start.isoformat()
            if any(s == 'busy' for a,b,s in relevant):
                slots[key] = 'busy'
                continue
            boundaries = sorted({start, end, *(max(start,a) for a,b,s in relevant), *(min(end,b) for a,b,s in relevant)})
            states = []
            for a,b in zip(boundaries, boundaries[1:]):
                covering = [s for left,right,s in relevant if left <= a and right >= b]
                if not covering:
                    break
                states.append('tentative' if 'tentative' in covering else 'available')
            else:
                if states:
                    slots[key] = 'tentative' if 'tentative' in states else 'available'
        participants.append(ParticipantAvailability(uid, slots))
    return rank_meeting_slots(participants)
