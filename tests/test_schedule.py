"""교신 겹침 판정 단위 테스트 (DB 없이 실행)."""
import unittest
from datetime import datetime, timedelta

from app.schedule import overlaps

T = datetime(2026, 12, 10, 0, 0, 0)


def at(minutes):
    return T + timedelta(minutes=minutes)


class OverlapsTest(unittest.TestCase):
    def test_overlapping(self):
        self.assertTrue(overlaps(at(0), at(10), at(5), at(15)))

    def test_contained(self):
        self.assertTrue(overlaps(at(0), at(10), at(2), at(3)))

    def test_back_to_back_without_margin(self):
        # 끝나는 순간 다음 교신 시작: 여유가 0이면 허용
        self.assertFalse(overlaps(at(0), at(10), at(10), at(20)))

    def test_margin_blocks_back_to_back(self):
        # 안테나 전환 여유 120초: 바로 이어지는 교신은 막는다
        self.assertTrue(overlaps(at(0), at(10), at(11), at(20), margin_s=120))

    def test_margin_allows_enough_gap(self):
        self.assertFalse(overlaps(at(0), at(10), at(13), at(20), margin_s=120))

    def test_symmetric(self):
        self.assertEqual(
            overlaps(at(0), at(10), at(11), at(20), 120),
            overlaps(at(11), at(20), at(0), at(10), 120),
        )


if __name__ == "__main__":
    unittest.main()
