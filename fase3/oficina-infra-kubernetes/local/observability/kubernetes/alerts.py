"""Install a private local alert delivery channel; no external notifications."""
import argparse
import json
from pathlib import Path
import subprocess

from alerts_bundle import bundle
from components import MARKER
from metrics import CONTEXT, NS, OWNER, apply_bundle, verify_cluster
from resources import public_trust


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--render', action='store_true')
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--load-cached-images', action='store_true')
    parser.add_argument('--kubeconfig', type=Path)
    parser.add_argument('--context', choices=[CONTEXT])
    args = parser.parse_args()
    if args.render == args.apply or (args.render and args.load_cached_images):
        parser.error('Choose render or apply; loading images requires apply')
    if args.render:
        print(json.dumps(bundle(), indent=2))
        return
    if not args.kubeconfig or not args.context:
        parser.error('Apply requires explicit kubeconfig and context')
    path = args.kubeconfig.resolve(strict=True)
    kube = ['kubectl', '--kubeconfig', str(path), '--context', args.context]
    owned = verify_cluster(kube, path)

    def run(parts):
        result = subprocess.run(kube + parts, capture_output=True, text=True, encoding='utf-8', timeout=220)
        if result.returncode:
            raise RuntimeError('Local alert channel step failed; native output omitted')
        return result.stdout

    auth = json.loads(run(['get', 'deployment', 'oficina-auth', '-n', 'oficina-fase3', '-o', 'json']))
    if not auth['spec']['template']['metadata'].get('annotations', {}).get(MARKER):
        raise ValueError('Install and validate component telemetry before the alert channel')
    apply_bundle(bundle(public_trust(owned)), kube, owned, args.load_cached_images)
    for name in ['alertmanager', 'oficina-alert-receiver']:
        run(['rollout', 'status', 'deployment/' + name, '-n', NS, '--timeout=180s'])
    print('Internal alert delivery ready; only a local webhook is configured. API/DB/HPA unchanged.')


if __name__ == '__main__':
    main()
