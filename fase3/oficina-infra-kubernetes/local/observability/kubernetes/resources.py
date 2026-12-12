"""Deploy local node/pod CPU and memory collection using owned kubelet public CAs."""
import argparse
import json
from pathlib import Path
import re
import ssl
import subprocess

from metrics import CONTEXT, apply_bundle, verify_cluster
from resource_bundle import NODES, bundle
from telemetry import API_NS, validate_api


def public_trust(owned_ids):
    certificates = {}
    for node_id in owned_ids:
        inspect = json.loads(subprocess.check_output(['docker', 'inspect', node_id], encoding='utf-8', timeout=20))[0]
        name = inspect['Name'].lstrip('/')
        if name not in NODES:
            raise ValueError('Owned node name is not in the resource collection allowlist')
        pem = subprocess.check_output(['docker', 'exec', node_id, 'cat', '/var/lib/kubelet/pki/kubelet.crt'],
                                      encoding='utf-8', timeout=20)
        blocks = re.findall(r'-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----', pem, re.S)
        remainder = re.sub(r'-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----', '', pem, flags=re.S).strip()
        if remainder or not blocks or len(pem) > 65536:
            raise ValueError('Kubelet trust file must contain only bounded public certificates')
        for block in blocks:
            ssl.PEM_cert_to_DER_cert(block)
        certificates[name + '.crt'] = pem
    if set(certificates) != {name + '.crt' for name in NODES}:
        raise ValueError('Public trust is missing an owned node')
    return certificates


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--render', action='store_true')
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--kubeconfig', type=Path)
    parser.add_argument('--context', choices=[CONTEXT])
    args = parser.parse_args()
    if args.render == args.apply:
        parser.error('Choose --render or --apply')
    if args.render:
        print(json.dumps(bundle(), indent=2))  # Empty trust placeholders; apply fills from verified nodes.
        return
    if not args.kubeconfig or not args.context:
        parser.error('Apply requires explicit --kubeconfig and --context')
    path = args.kubeconfig.resolve(strict=True)
    kube = ['kubectl', '--kubeconfig', str(path), '--context', args.context]
    owned = verify_cluster(kube, path)
    deployment = json.loads(subprocess.check_output(kube + ['get', 'deployment', 'oficina-api', '-n', API_NS, '-o', 'json'],
                                                   encoding='utf-8', timeout=20))
    validate_api(deployment)
    if not deployment['spec']['template'].get('metadata', {}).get('annotations', {}).get('oficina.fiap.local/telemetry-sha'):
        raise ValueError('Apply telemetry.py and validate its API sidecars before this extension')
    apply_bundle(bundle(public_trust(owned)), kube, owned)
    print('Verified-TLS kubelet collection ready; API template and HPA were not patched.')


if __name__ == '__main__':
    main()
