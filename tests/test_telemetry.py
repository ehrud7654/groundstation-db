"""텔레메트리 파티션 DDL·합성값 단위 테스트 (DB 없이 실행)."""
import random
import unittest
from datetime import date, datetime

from app.telemetry_gen import partition_ddl, samples


class PartitionDdlTest(unittest.TestCase):
    def test_daily_partitions_and_pmax(self):
        ddl = partition_ddl(date(2026, 12, 8), date(2026, 12, 10))
        self.assertIn("PARTITION p20261208 VALUES LESS THAN (TO_DAYS('2026-12-09'))", ddl)
        self.assertIn("PARTITION p20261210 VALUES LESS THAN (TO_DAYS('2026-12-11'))", ddl)
        self.assertTrue(ddl.rstrip().endswith("PARTITION pmax VALUES LESS THAN MAXVALUE\n)".rstrip()))
        self.assertEqual(ddl.count("PARTITION p2026"), 3)

    def test_crosses_month(self):
        ddl = partition_ddl(date(2026, 12, 31), date(2027, 1, 1))
        self.assertIn("p20261231 VALUES LESS THAN (TO_DAYS('2027-01-01'))", ddl)
        self.assertIn("p20270101 VALUES LESS THAN (TO_DAYS('2027-01-02'))", ddl)


class SamplesTest(unittest.TestCase):
    def test_one_row_per_second_inclusive(self):
        aos = datetime(2026, 12, 10, 1, 0, 0)
        los = datetime(2026, 12, 10, 1, 10, 0)
        rows = list(samples((7, 25544, 1, aos, los), random.Random(0)))
        self.assertEqual(len(rows), 601)
        self.assertEqual(rows[0][2], aos)
        self.assertEqual(rows[-1][2], los)

    def test_rssi_strongest_mid_pass(self):
        aos = datetime(2026, 12, 10, 1, 0, 0)
        los = datetime(2026, 12, 10, 1, 10, 0)
        rows = list(samples((7, 25544, 1, aos, los), random.Random(0)))
        self.assertGreater(rows[300][6], rows[0][6] + 15)


if __name__ == "__main__":
    unittest.main()
