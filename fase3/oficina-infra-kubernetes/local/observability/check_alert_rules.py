"""Run production PromQL alert scenarios in the pinned, network-isolated promtool."""
from pathlib import Path
import re
import subprocess

import yaml


def main():
    root = Path(__file__).resolve().parent
    image = yaml.safe_load((root / 'docker-compose.yaml').read_text(encoding='utf-8'))['services']['prometheus']['image']
    if not re.fullmatch(r'prom/prometheus:[^@\s]+@sha256:[a-f0-9]{64}', image):
        raise ValueError('Only the pinned Prometheus image is accepted')
    result = subprocess.run(['docker', 'run', '--rm', '--network=none', '--read-only', '--cap-drop=ALL',
        '--tmpfs', '/tmp:rw,noexec,nosuid,size=64m', '--user=65534:65534',
        '--mount', f'type=bind,src={root},dst=/work,readonly', '--entrypoint=/bin/promtool', image,
        'test', 'rules', '/work/prometheus/tests/alerts.test.yaml'], capture_output=True, text=True, timeout=120)
    print(result.stdout, end='')
    if result.returncode:
        print(result.stderr, end='')
        raise SystemExit(result.returncode)
    scenarios = yaml.safe_load((root / 'prometheus/tests/alerts.test.yaml').read_text(encoding='utf-8'))['tests']
    assertions = sum(len(s.get('alert_rule_test', [])) for s in scenarios)
    print(f'Alert rules passed: {len(scenarios)} scenarios, {assertions} lifecycle assertions; source rules unchanged.')


if __name__ == '__main__':
    main()
