"""통과 묶기 로직 단위 테스트 (DB·네트워크 없이 실행).

python -m unittest discover -s tests
"""
import unittest

from app.passes import group_events


class GroupEventsTest(unittest.TestCase):
    def test_complete_passes(self):
        times = [1, 2, 3, 10, 11, 12]
        events = [0, 1, 2, 0, 1, 2]
        self.assertEqual(group_events(times, events), [(1, 2, 3), (10, 11, 12)])

    def test_drops_pass_cut_at_window_start(self):
        # 계산 시작 시점에 이미 위성이 떠 있으면 AOS 없이 TCA부터 나온다
        self.assertEqual(group_events([1, 2, 5, 6, 7], [1, 2, 0, 1, 2]), [(5, 6, 7)])

    def test_drops_pass_cut_at_window_end(self):
        self.assertEqual(group_events([1, 2, 3, 8, 9], [0, 1, 2, 0, 1]), [(1, 2, 3)])

    def test_keeps_first_culmination(self):
        self.assertEqual(group_events([1, 2, 3, 4], [0, 1, 1, 2]), [(1, 2, 4)])

    def test_rise_and_set_without_culmination(self):
        self.assertEqual(group_events([1, 2], [0, 2]), [])


if __name__ == "__main__":
    unittest.main()
