import re
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.request import urlopen

from django.conf import settings
from django.core.cache import cache

METRIC_RE = re.compile(r'^(\w+)(?:\{(.*)\})? (\S+)$')
LABEL_RE = re.compile(r'(\w+)="((?:[^"\\]|\\.)*)"')
FETCH_TIMEOUT = 1
REQUIRED = {'name', 'mem_total', 'mem_available', 'load1', 'load5', 'load15'}


def parse_metrics(text):
    """Prometheus text format -> [(name, labels, value)]."""
    rows = []
    for line in text.splitlines():
        match = METRIC_RE.match(line)
        if match:
            rows.append((match.group(1), dict(LABEL_RE.findall(match.group(2) or '')), float(match.group(3))))
    return rows


def summarize(rows):
    stats = {'cpu_busy': 0.0, 'cpu_total': 0.0, 'cpus': set()}
    for name, labels, value in rows:
        if name == 'node_cpu_seconds_total':
            stats['cpus'].add(labels.get('cpu'))
            stats['cpu_total'] += value
            if labels.get('mode') not in ('idle', 'iowait'):
                stats['cpu_busy'] += value
        elif name == 'node_uname_info':
            stats['name'] = labels.get('nodename')
        elif name == 'node_memory_MemTotal_bytes':
            stats['mem_total'] = value
        elif name == 'node_memory_MemAvailable_bytes':
            stats['mem_available'] = value
        elif name in ('node_filesystem_size_bytes', 'node_filesystem_avail_bytes') and labels.get('mountpoint') == '/':
            stats[name] = value
        elif name in ('node_load1', 'node_load5', 'node_load15'):
            stats[name[5:]] = value
    stats['cpus'] = len(stats['cpus'])
    return stats


def cpu_percent(prev, cur):
    total = cur['cpu_total'] - prev['cpu_total']
    return round(100 * (cur['cpu_busy'] - prev['cpu_busy']) / total, 1) if total > 0 else 0.0


def _endpoints():
    # a target like tasks.node-exporter:9100 resolves to one address per swarm node
    endpoints = []
    for target in settings.SERVER_STATS_TARGETS:
        host, port = target.rsplit(':', 1)
        try:
            addresses = {info[4][0] for info in socket.getaddrinfo(host, int(port), socket.AF_INET, socket.SOCK_STREAM)}
        except OSError:
            endpoints.append((target, None))
            continue
        endpoints.extend((target, '%s:%s' % (address, port)) for address in sorted(addresses))
    return endpoints


def _fetch(endpoint):
    try:
        with urlopen('http://%s/metrics' % endpoint, timeout=FETCH_TIMEOUT) as response:
            stats = summarize(parse_metrics(response.read().decode()))
    except (OSError, ValueError):
        return None
    if not REQUIRED <= stats.keys():
        return None
    stats['time'] = time.monotonic()
    return stats


def _server(stats):
    mem_used = stats['mem_total'] - stats['mem_available']
    disk_total = stats.get('node_filesystem_size_bytes', 0)
    disk_used = disk_total - stats.get('node_filesystem_avail_bytes', 0)
    return {
        'name': stats['name'],
        'cpus': stats['cpus'],
        'cpu_percent': stats['cpu_percent'],
        'mem_used': mem_used,
        'mem_total': stats['mem_total'],
        'mem_percent': round(100 * mem_used / stats['mem_total'], 1),
        'disk_used': disk_used,
        'disk_total': disk_total,
        'disk_percent': round(100 * disk_used / disk_total, 1) if disk_total else 0.0,
        'load': [stats['load1'], stats['load5'], stats['load15']],
    }


def get_server_stats():
    """Live usage of every server running node_exporter, for the admin dashboard."""
    endpoints = _endpoints()
    reachable = [endpoint for _, endpoint in endpoints if endpoint]
    with ThreadPoolExecutor(max_workers=max(len(reachable), 1)) as pool:
        samples = dict(zip(reachable, pool.map(_fetch, reachable)))

    # CPU % needs two readings: reuse the cached previous one, or take a second one now
    previous = {endpoint: cache.get('server_stats:cpu:%s' % endpoint) for endpoint in reachable}
    resample = [endpoint for endpoint in reachable if samples[endpoint] and
                not (previous[endpoint] and 0 < samples[endpoint]['time'] - previous[endpoint]['time'] < 120)]
    if resample:
        time.sleep(0.5)
        with ThreadPoolExecutor(max_workers=len(resample)) as pool:
            for endpoint, stats in zip(resample, pool.map(_fetch, resample)):
                if stats:
                    previous[endpoint], samples[endpoint] = samples[endpoint], stats

    servers, errors = [], []
    for target, endpoint in endpoints:
        stats = samples.get(endpoint)
        if not stats:
            errors.append(endpoint or target)
            continue
        prev = previous[endpoint]
        if prev is None:
            stats['cpu_percent'] = None  # second reading failed
        elif stats['time'] - prev['time'] < 1 and 'cpu_percent' in prev:
            stats['cpu_percent'] = prev['cpu_percent']  # too soon after the last reading for a stable delta
        else:
            stats['cpu_percent'] = cpu_percent(prev, stats)
            cache.set('server_stats:cpu:%s' % endpoint, stats, 300)
        servers.append(_server(stats))
    return {'servers': sorted(servers, key=lambda server: server['name'] or ''), 'errors': errors}
