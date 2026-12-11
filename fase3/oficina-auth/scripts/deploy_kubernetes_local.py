"""Install local auth using explicit reader credentials and RSA keys; never print secrets."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import subprocess


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kubeconfig', required=True, type=Path)
    parser.add_argument('--context', required=True, choices=['kind-oficina-local-fase3'])
    parser.add_argument('--database-config', required=True, type=Path)
    parser.add_argument('--key-directory', required=True, type=Path)
    parser.add_argument('--image', default='oficina-auth:fase3-local')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    if not re.fullmatch(r'oficina-auth:[a-z0-9][a-z0-9_.-]{0,127}', args.image):
        raise ValueError('Use an explicit local oficina-auth image tag')
    base = ['kubectl','--kubeconfig',str(args.kubeconfig.resolve(strict=True)),'--context',args.context]
    def command(parts, data=None):
        result = subprocess.run(base + parts, input=data, text=True, encoding='utf-8', capture_output=True, timeout=180)
        if result.returncode:
            raise RuntimeError('Kubernetes auth deployment failed; sensitive details were omitted')
        return result.stdout
    config = json.loads(command(['config','view','--minify','-o','json']))
    if not re.fullmatch(r'https://127\.0\.0\.1:[0-9]+', config['clusters'][0]['cluster']['server']):
        raise ValueError('Only the isolated local Kubernetes API is accepted')
    nodes = json.loads(command(['get','nodes','-o','json']))['items']
    if not nodes or any(not node['metadata']['name'].startswith('oficina-local-fase3-') for node in nodes):
        raise ValueError('Node names do not match the isolated Fase 3 cluster')
    command(['get','namespace','oficina-fase3'])
    credentials = {}
    for line in args.database_config.read_text(encoding='utf-8-sig').splitlines():
        key, separator, value = line.partition('=')
        if not separator or key in credentials or key not in {'JDBC_DATABASE_URL','DB_USERNAME','DB_PASSWORD'} or not value:
            raise ValueError('Invalid explicit reader configuration')
        credentials[key] = value
    expected_url = 'jdbc:postgresql://postgres.oficina-db-test-fase3.svc.cluster.local:5432/oficina_db'
    if (set(credentials) != {'JDBC_DATABASE_URL','DB_USERNAME','DB_PASSWORD'}
            or credentials['JDBC_DATABASE_URL'] != expected_url or credentials['DB_USERNAME'] != 'oficina_auth_reader'):
        raise ValueError('Unexpected database or reader role')
    keys = {name: (args.key_directory/name).read_text(encoding='ascii') for name in ('private.pem','public.pem')}
    if not keys['private.pem'].startswith('-----BEGIN PRIVATE KEY-----') or not keys['public.pem'].startswith('-----BEGIN PUBLIC KEY-----'):
        raise ValueError('Expected PKCS8 private and X509 public keys')
    credentials['AUTH_KID'] = 'local-k8s-' + hashlib.sha256(keys['public.pem'].encode()).hexdigest()[:16]
    image = args.image
    inspected = subprocess.run(['docker','image','inspect',image,'--format','{{.Id}}'],
        text=True,encoding='utf-8',capture_output=True,check=True)
    image_id = inspected.stdout.strip()
    if not re.fullmatch(r'sha256:[0-9a-f]{64}',image_id):
        raise ValueError('Unexpected local auth image identity')
    loaded = subprocess.run(['kind','load','docker-image',image,'--name','oficina-local-fase3'],
        text=True,encoding='utf-8',capture_output=True,timeout=300)
    if loaded.returncode:
        raise RuntimeError('Could not load the selected auth image into the isolated cluster')
    for name, values in [('oficina-auth-runtime',credentials),('oficina-auth-keys',keys)]:
        secret = {'apiVersion':'v1','kind':'Secret','metadata':{'name':name,'namespace':'oficina-fase3'},
                  'type':'Opaque','data':{key:base64.b64encode(value.encode()).decode() for key,value in values.items()}}
        command(['apply','--server-side','--field-manager=oficina-local-auth','-f','-'], json.dumps(secret))
    deployment = json.loads((root/'k8s/local/deployment.json').read_text(encoding='utf-8'))
    deployment['spec']['template']['spec']['containers'][0]['image'] = image
    revision = hashlib.sha256(json.dumps({'credentials':credentials,'keys':keys,'image_id':image_id},sort_keys=True).encode()).hexdigest()
    deployment['spec']['template']['metadata']['annotations'] = {
        'oficina.fiap.local/runtime-hash':revision, 'oficina.fiap.local/image-id':image_id}
    command(['apply','-f','-'],json.dumps(deployment))
    command(['apply','-f',str(root/'k8s/local/service.json')])
    command(['-n','oficina-fase3','rollout','status','deployment/oficina-auth','--timeout=150s'])
    print('Local Kubernetes auth is ready; credentials and key material were not printed.')


if __name__ == '__main__':
    main()
