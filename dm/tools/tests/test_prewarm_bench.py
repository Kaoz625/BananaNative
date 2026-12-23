"""Log snapshots must stay comparable even when runs differ in length."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import prewarm_bench as bench

HEADER = """[dm] build: commit abc, profile 0100152000022000
[dm] [vk] driver: test
), driver ID 8, conformance 1.3.1.0, driver version 0x1234
"""
STATS = """[dm] [vk] prewarm graphics: 8 prepared, 5 ready at first use, 1 in progress, 10 distinct requests, 55.0 ms in lookups >=1 ms, 2 lookups >=16 ms
[dm] [vk] prewarm scheduling: 4 predicted picks, 1 cadence backoffs, 3 compute lookups >=16 ms
[dm] [nvn] pipelines up to frame 300: 10 graphics + 5 compute pipelines (0 failed, 0 compute)
"""


class Benchmark(unittest.TestCase):
    def test_scene_parts(self):
        line = "prewarm scene: 3 registered pairs tried in 243.5 ms\n"
        stats = STATS.rstrip() + ", prepared shader parts used 4/6\n"
        result = bench.compare(HEADER + STATS, HEADER + line + stats)
        self.assertNotIn("scene_pairs", result["before"])
        self.assertEqual(result["after"]["scene_pairs"], 3)
        self.assertEqual(result["after"]["scene_ms"], 243.5)
        self.assertEqual(result["after"]["parts_used"], 4)
        self.assertEqual(result["after"]["parts_built"], 6)

    def test_retirement(self):
        line = "graphics retirement: 70 retired, 32 demanded again, 4 large, 15 within 8 frames, 11 retired below reserve\n"
        result = bench.compare(HEADER + STATS, HEADER + line + STATS)
        self.assertNotIn("rebuilds", result["before"])
        self.assertEqual(result["after"]["rebuilds"], 32)
        self.assertEqual(result["after"]["critical_rebuilds"], 11)

    def test_common_frame(self):
        audio = 'audio #0 device callbacks 2000: in these 2000, 3 underruns\n'
        before = HEADER + STATS + audio + STATS.replace('frame 300', 'frame 600')
        after = HEADER + audio + STATS
        result = bench.compare(before, after)
        self.assertEqual(result['frame'], 300)
        self.assertIsNone(result['before']['underruns'])
        self.assertEqual(result['after']['underruns'], 3)
        self.assertEqual(result['after']['slow_compute'], 3)
        self.assertEqual(result['before']['lookup_ms'], 55)
        self.assertIsNone(result['before']['hold_s'])

    def test_incomplete_or_unmatched(self):
        run = HEADER + STATS
        for other in (HEADER, run.replace('0x1234', '0x5678'), run.replace('0100', '0400'),
                      run.replace('prewarm scheduling', 'other'), run.replace('frame 300', 'frame 600')):
            with self.assertRaises(ValueError):
                bench.compare(run, other)
        with self.assertRaises(ValueError):
            bench.compare(run, run, 600)

    def test_memory(self):
        ram = 'MemAvailable: 100 kB\nMemAvailable: 4096 kB VmRSS: 5120 kB 3145728\nMemAvailable: 2048 kB VmRSS: 1024 kB\n'
        self.assertEqual(bench.memory(ram), dict(min_available=2, peak_rss=5, peak_kgsl=3))


if __name__ == '__main__':
    unittest.main()
