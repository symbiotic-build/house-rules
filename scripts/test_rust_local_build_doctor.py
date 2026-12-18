"""Tests for scripts/rust_local_build_doctor.py."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rust_local_build_doctor as doctor  # noqa: E402


class DoctorTest(unittest.TestCase):
    def test_parse_vm_stat_computes_available_gib(self):
        sample = (
            "Mach Virtual Memory Statistics: (page size of 16384 bytes)\n"
            "Pages free:                               10000.\n"
            "Pages active:                            100000.\n"
            "Pages inactive:                          200000.\n"
            "Pages speculative:                         5000.\n"
            "Pages purgeable:                          50000.\n"
            "Swapouts:                                  1234.\n"
        )
        parsed = doctor.parse_vm_stat(sample)
        expected_avail = round((10000 + 200000 + 5000 + 50000) * 16384 / (1024**3), 2)
        self.assertEqual(parsed["available_gib"], expected_avail)
        self.assertEqual(parsed["swapouts"], 1234)

    def test_parse_proc_meminfo(self):
        sample = "MemTotal:       65536000 kB\nMemFree:        1048576 kB\nMemAvailable:   16777216 kB\n"
        parsed = doctor.parse_proc_meminfo(sample)
        self.assertEqual(parsed["free_gib"], 1.0)
        self.assertEqual(parsed["available_gib"], 16.0)

    def test_multiple_kache_stores_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / "Library/Caches/kache").mkdir(parents=True)
            (home / ".cache/kache").mkdir(parents=True)
            with mock.patch("shutil.which", return_value=None):
                info, findings = doctor.check_caches(home)
            self.assertEqual(len(info["stores"]), 2)
            self.assertTrue(any("multiple kache stores" in f for f in findings))

    def test_low_memory_flagged(self):
        with mock.patch.object(sys, "platform", "darwin"), mock.patch(
            "subprocess.run",
            return_value=mock.Mock(
                returncode=0,
                stdout="Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free: 100.\nPages inactive: 100.\n",
                stderr="",
            ),
        ):
            stats, findings = doctor.check_memory(8.0)
        self.assertLess(stats["available_gib"], 1.0)
        self.assertEqual(len(findings), 1)
        self.assertIn("low available RAM", findings[0])

    def test_boundary_rounding_and_invalid_target_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing = root / "missing"
            file_path = root / "not-a-dir"
            file_path.write_text("x", encoding="utf-8")
            with mock.patch("shutil.which", return_value="/usr/bin/du"):
                entries, findings = doctor.check_target_roots([missing, file_path], 30.0)
            self.assertEqual(entries, [])
            self.assertEqual(len(findings), 2)
            self.assertTrue(all("invalid target root" in f for f in findings))

            # 8 GiB - 1 MiB (8_387_584 kB) rounds to 8.00 GiB but must trigger < 8.0 GiB
            with mock.patch.object(sys, "platform", "linux"), mock.patch.object(
                Path, "is_file", return_value=True
            ), mock.patch.object(
                Path,
                "read_text",
                return_value="MemTotal: 65536000 kB\nMemAvailable: 8387584 kB\n",
            ):
                stats, mem_findings = doctor.check_memory(8.0)
            self.assertEqual(stats["available_gib"], 8.0)
            self.assertEqual(len(mem_findings), 1)
            self.assertIn("low available RAM", mem_findings[0])

            # 30 GiB + 3 MiB (31_460_352 KiB) rounds to 30.00 GiB but must trigger > 30.0 GiB
            checkout = root / "repo"
            (checkout / "target").mkdir(parents=True)
            with mock.patch("shutil.which", return_value="/usr/bin/du"), mock.patch(
                "subprocess.run",
                return_value=mock.Mock(returncode=0, stdout="31460352\t/tmp/repo/target\n", stderr=""),
            ):
                t_entries, t_findings = doctor.check_target_roots([root], 30.0)
            self.assertEqual(t_entries[0]["gib"], 30.0)
            self.assertEqual(len(t_findings), 1)
            self.assertIn("oversized unshared target dir", t_findings[0])


if __name__ == "__main__":
    unittest.main()
