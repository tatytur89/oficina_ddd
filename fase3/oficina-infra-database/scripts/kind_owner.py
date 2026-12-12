"""Standalone read-only identity gate for the explicitly owned disposable kind cluster."""
import json
from pathlib import Path
import re
import subprocess
import urllib.parse

CONTEXT = "kind-oficina-local-fase3"

def verify_cluster(kube, kubeconfig):
    """Bind the selected API to the existing owner marker and Docker node identities."""
    def command(parts):
        result = subprocess.run(parts, capture_output=True, text=True, encoding='utf-8', timeout=30)
        if result.returncode:
            raise RuntimeError('Cluster ownership check failed; native output omitted')
        return result.stdout.strip()

    config = json.loads(command(kube + ['config', 'view', '--minify', '-o', 'json']))
    if any(u.get('user', {}).get('exec') or u.get('user', {}).get('auth-provider') for u in config.get('users', [])):
        raise ValueError('External credential plugins are not accepted')
    server = config['clusters'][0]['cluster']['server']
    if config.get('current-context') != CONTEXT or not re.fullmatch(r'https://127\.0\.0\.1:[0-9]+', server):
        raise ValueError('Only the selected loopback kind context is accepted')
    owner = json.loads((kubeconfig.parent / 'owner.json').read_text(encoding='utf-8-sig'))
    if (owner.get('name') != 'oficina-local-fase3' or owner.get('status') != 'ready'
            or Path(owner.get('root', '')).resolve() != kubeconfig.parent.parent):
        raise ValueError('Cluster ownership marker mismatch')
    if command(['docker', 'info', '--format', '{{.ID}}']) != owner.get('engine_id'):
        raise ValueError('Docker Engine ownership mismatch')
    ids = command(['docker', 'ps', '-aq', '--no-trunc', '--filter', 'label=io.x-k8s.kind.cluster=oficina-local-fase3']).split()
    if len(ids) != 2 or set(ids) != set(owner.get('node_ids', [])):
        raise ValueError('Owned node container identities differ')
    nodes = json.loads(command(['docker', 'inspect', *ids]))
    control = [n for n in nodes if n['Config']['Labels'].get('io.x-k8s.kind.role') == 'control-plane']
    if len(control) != 1 or not all(n['State']['Running'] for n in nodes):
        raise ValueError('Owned nodes must be running')
    bindings = control[0]['NetworkSettings']['Ports'].get('6443/tcp') or []
    if not any(b.get('HostIp') == '127.0.0.1' and b.get('HostPort') == str(urllib.parse.urlsplit(server).port) for b in bindings):
        raise ValueError('Kubeconfig does not point to the owned control-plane')
    live = json.loads(command(kube + ['get', 'nodes', '-o', 'json']))['items']
    if {n['metadata']['name'] for n in live} != {'oficina-local-fase3-control-plane', 'oficina-local-fase3-worker'}:
        raise ValueError('Unexpected cluster nodes')
    if not all(any(c['type'] == 'Ready' and c['status'] == 'True' for c in n['status']['conditions']) for n in live):
        raise ValueError('Owned nodes are not ready')
    return ids
