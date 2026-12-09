"""Replica diff 판정 단위 테스트 (DB 없이 실행)."""
import unittest

from app.repair import diff


class DiffTest(unittest.TestCase):
    def test_same(self):
        self.assertEqual(diff({(1,): "a", (2,): "b"}, {(1,): "a", (2,): "b"}), ([], [], []))

    def test_missing_extra_changed(self):
        primary = {(1,): "a", (2,): "b", (3,): "c"}
        replica = {(1,): "a", (3,): "X", (4,): "d"}
        self.assertEqual(diff(primary, replica), ([(2,)], [(4,)], [(3,)]))

    def test_composite_key(self):
        primary = {(25544, 1, "t1"): "a"}
        replica = {(25544, 2, "t1"): "a"}
        self.assertEqual(diff(primary, replica), ([(25544, 1, "t1")], [(25544, 2, "t1")], []))


if __name__ == "__main__":
    unittest.main()
