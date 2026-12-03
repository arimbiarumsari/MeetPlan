import unittest
from app.scheduling import rank_intervals


class IntervalTests(unittest.TestCase):
    def row(self, uid, start, end, state='available'):
        return dict(user_id=uid, slot=f'2026-12-04T{start}:00+00:00', end_slot=f'2026-12-04T{end}:00+00:00', state=state)

    def test_full_duration_required(self):
        rows = [self.row('a','09:00','11:00'),self.row('b','09:00','09:30')]
        self.assertEqual(rank_intervals(['a','b'], rows, 60), [])

    def test_overlap_and_busy_exclusion(self):
        rows = [self.row('a','09:00','11:00'),self.row('b','09:30','11:00','tentative'),self.row('a','10:30','11:00','busy')]
        result = rank_intervals(['a','b'], rows, 60)
        self.assertEqual(len(result), 1)
        self.assertIn('09:30', result[0]['slot'])
        self.assertEqual(result[0]['score'], .75)

    def test_adjacent_ranges_cover_duration(self):
        rows = [self.row('a','09:00','09:30'), self.row('a','09:30','10:00')]
        result = rank_intervals(['a'], rows, 60)
        self.assertEqual(len(result), 1)

    def test_missing_participant_excluded(self):
        self.assertEqual(rank_intervals(['a','b'], [self.row('a','09:00','11:00')], 60), [])
