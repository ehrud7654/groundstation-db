"""통과 묶기·병합 로직 단위 테스트 (DB·네트워크 없이 실행).

python -m unittest discover -s tests
"""
import unittest

from app.passes import Pass, group_events, merge_pass

# 계산 구간: 시작 0, 끝 100
T0, T1 = 0, 100


class GroupEventsTest(unittest.TestCase):
    def test_complete_passes(self):
        times = [1, 2, 3, 10, 11, 12]
        events = [0, 1, 2, 0, 1, 2]
        self.assertEqual(
            group_events(times, events, T0, T1),
            [(1, 2, 3, False, False), (10, 11, 12, False, False)],
        )

    def test_keeps_first_culmination(self):
        self.assertEqual(group_events([1, 2, 3, 4], [0, 1, 1, 2], T0, T1), [(1, 2, 4, False, False)])

    def test_rise_and_set_without_culmination(self):
        self.assertEqual(group_events([1, 2], [0, 2], T0, T1), [])

    # --- 잘린 통과(partial pass) ---

    def test_window_starts_while_rising(self):
        # 계산 시작 시점에 이미 떠 있고 아직 올라가는 중: AOS 없이 TCA부터
        self.assertEqual(
            group_events([1, 2, 5, 6, 7], [1, 2, 0, 1, 2], T0, T1),
            [(T0, 1, 2, True, False), (5, 6, 7, False, False)],
        )

    def test_window_starts_after_culmination(self):
        # 최대점을 지나 내려가는 중에 시작 (현직자 글의 Partial 패스와 같은 상황)
        self.assertEqual(
            group_events([3, 10, 11, 12], [2, 0, 1, 2], T0, T1),
            [(T0, T0, 3, True, False), (10, 11, 12, False, False)],
        )

    def test_window_ends_after_culmination(self):
        self.assertEqual(
            group_events([1, 2, 3, 98, 99], [0, 1, 2, 0, 1], T0, T1),
            [(1, 2, 3, False, False), (98, 99, T1, False, True)],
        )

    def test_window_ends_while_rising(self):
        # 최대점 전이면 구간 안의 최고점은 끝 시각
        self.assertEqual(group_events([99], [0], T0, T1), [(99, T1, T1, False, True)])

    def test_clipped_at_both_ends(self):
        self.assertEqual(group_events([50], [1], T0, T1), [(T0, 50, T1, True, True)])

    def test_without_window_drops_partials(self):
        # 구간을 주지 않으면 이전처럼 온전한 통과만 남긴다
        self.assertEqual(
            group_events([1, 2, 5, 6, 7, 98], [1, 2, 0, 1, 2, 0]), [(5, 6, 7, False, False)]
        )


class MergePassTest(unittest.TestCase):
    full = Pass(aos=10, tca=15, los=20, max_elevation_deg=60.0)

    def test_new_pass_without_existing(self):
        self.assertEqual(merge_pass(None, self.full), self.full)

    def test_clipped_start_keeps_real_aos(self):
        # 다음 실행이 통과 도중(시각 13)에 시작: 실제 AOS·TCA·최대 앙각을 잃지 않는다
        new = Pass(aos=13, tca=15, los=20, max_elevation_deg=59.0, aos_clipped=True)
        self.assertEqual(merge_pass(self.full, new), self.full)

    def test_clipped_end_is_completed_later(self):
        # 이전 실행에서 끝이 잘렸던 통과가 다음 실행에서 온전히 계산되면 FULL로 승격
        old = Pass(aos=10, tca=15, los=18, max_elevation_deg=60.0, los_clipped=True)
        self.assertEqual(merge_pass(old, self.full), self.full)

    def test_clipped_end_does_not_shorten_known_los(self):
        new = Pass(aos=10, tca=15, los=17, max_elevation_deg=60.0, los_clipped=True)
        self.assertEqual(merge_pass(self.full, new).los, 20)

    def test_clipped_end_before_peak_keeps_real_peak(self):
        # 실제 DB 시험(B4)에서 찾은 버그: 최고점 전에 끝난 계산이 TCA·최대 앙각을 덮어썼다
        new = Pass(aos=10, tca=13, los=13, max_elevation_deg=40.0, los_clipped=True)
        self.assertEqual(merge_pass(self.full, new), self.full)

    def test_both_clipped_start_keeps_earlier_aos(self):
        # 둘 다 시작이 잘렸으면 더 일찍 시작해 통과를 더 많이 본 쪽을 유지
        old = Pass(aos=12, tca=15, los=20, max_elevation_deg=60.0, aos_clipped=True)
        new = Pass(aos=17, tca=17, los=20, max_elevation_deg=45.0, aos_clipped=True)
        self.assertEqual(merge_pass(old, new), old)

    def test_partial_start_promoted_to_full(self):
        old = Pass(aos=17, tca=17, los=20, max_elevation_deg=45.0, aos_clipped=True)
        self.assertEqual(merge_pass(old, self.full), self.full)

    def test_newer_full_pass_wins(self):
        # 새 TLE로 다시 계산한 온전한 통과는 그대로 반영
        new = Pass(aos=11, tca=16, los=21, max_elevation_deg=61.0)
        self.assertEqual(merge_pass(self.full, new), new)


if __name__ == "__main__":
    unittest.main()
