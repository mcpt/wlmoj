from django.test import SimpleTestCase

from judge.utils.server_stats import cpu_percent, parse_metrics, summarize

SAMPLE = '''# HELP node_cpu_seconds_total Seconds the CPUs spent in each mode.
# TYPE node_cpu_seconds_total counter
node_cpu_seconds_total{cpu="0",mode="idle"} 90
node_cpu_seconds_total{cpu="0",mode="iowait"} 5
node_cpu_seconds_total{cpu="0",mode="user"} 5
node_cpu_seconds_total{cpu="1",mode="idle"} 100
node_filesystem_avail_bytes{device="/dev/vda1",fstype="ext4",mountpoint="/"} 2.5e+10
node_filesystem_avail_bytes{device="tmpfs",fstype="tmpfs",mountpoint="/run"} 1e+08
node_filesystem_size_bytes{device="/dev/vda1",fstype="ext4",mountpoint="/"} 5e+10
node_load1 0.5
node_load5 0.25
node_load15 0.125
node_memory_MemAvailable_bytes 1.5e+09
node_memory_MemTotal_bytes 2e+09
node_uname_info{domainname="(none)",nodename="spacewar",version="#212-Ubuntu SMP"} 1
'''


class ServerStatsTestCase(SimpleTestCase):
    def test_summarize(self):
        stats = summarize(parse_metrics(SAMPLE))
        self.assertEqual(stats['name'], 'spacewar')
        self.assertEqual(stats['cpus'], 2)
        self.assertEqual(stats['cpu_busy'], 5)
        self.assertEqual(stats['cpu_total'], 200)
        self.assertEqual(stats['mem_total'], 2e9)
        self.assertEqual(stats['node_filesystem_avail_bytes'], 2.5e10)
        self.assertEqual([stats['load1'], stats['load5'], stats['load15']], [0.5, 0.25, 0.125])

    def test_cpu_percent(self):
        self.assertEqual(cpu_percent({'cpu_busy': 5, 'cpu_total': 200}, {'cpu_busy': 35, 'cpu_total': 300}), 30.0)
        self.assertEqual(cpu_percent({'cpu_busy': 5, 'cpu_total': 200}, {'cpu_busy': 5, 'cpu_total': 200}), 0.0)
