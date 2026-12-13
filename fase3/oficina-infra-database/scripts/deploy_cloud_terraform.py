"""Validate cloud Terraform inputs offline, or apply one guarded saved plan explicitly."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
STACKS = {
    'oficina-infra-kubernetes': {'platform': 'cloud/platform', 'addons': 'cloud/addons', 'entry': 'cloud/entry', 'delivery': 'cloud/delivery'},
    'oficina-infra-database': {'database': 'cloud/database'},
    'oficina-auth': {'auth': 'cloud/function'},
}
KEYS = {'component', 'stack', 'environment', 'aws_region', 'aws_account_id', 'role_arn', 'backend', 'variables'}


def require(value):
    if not value:
        raise ValueError('Cloud Terraform contract or plan refused')


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result)
        result[key] = value
    return result


def validate_config(config, component, stack, environment):
    require(isinstance(config, dict) and set(config) == KEYS)
    require(component in STACKS and stack in STACKS[component] and environment in {'dev', 'prod'})
    require(config['component'] == component and config['stack'] == stack and config['environment'] == environment)
    account, region = config['aws_account_id'], config['aws_region']
    require(isinstance(account, str) and re.fullmatch('[0-9]{12}', account))
    require(isinstance(region, str) and re.fullmatch('[a-z]{2}-[a-z]+-[0-9]', region))
    role = re.fullmatch(f'arn:aws:iam::{account}:role/(?P<project>[a-z][a-z0-9-]*)-{environment}-github-terraform-{stack}', config['role_arn']) if isinstance(config['role_arn'], str) else None
    require(role is not None)
    backend = config['backend']
    require(isinstance(backend, dict) and set(backend) == {'bucket', 'key', 'region', 'encrypt', 'use_lockfile'})
    require(isinstance(backend['bucket'], str) and re.fullmatch('[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]', backend['bucket'])
            and '..' not in backend['bucket'] and not re.fullmatch('[0-9.]+', backend['bucket']))
    require(backend['key'] == f'oficina/{environment}/{stack}.tfstate' and backend['region'] == region
            and backend['encrypt'] is True and backend['use_lockfile'] is True)
    variables = config['variables']
    require(isinstance(variables, dict))
    require(not any(re.search('password|private_key|access_key|secret_value|token', key, re.I) for key in variables))
    require(variables.get('aws_region' if stack != 'auth' else 'region') == region)
    if stack != 'addons':
        require(variables.get('environment') == environment)
    if 'cluster_name' in variables:
        require(variables['cluster_name'] == role.group('project') + '-' + environment)
    if stack not in {'auth', 'addons'}:
        require(variables.get('project_name', 'oficina-ddd') == role.group('project'))
    if stack == 'auth':
        require(not {'artifact_jar', 'artifact_sha256', 'source_commit'} & variables.keys())
    return STACKS[component][stack]


def guard_plan(plan):
    require(isinstance(plan, dict) and plan.get('errored') is not True)
    require(isinstance(plan.get('format_version'), str) and re.fullmatch(r'1\.[0-9]+', plan['format_version']))
    require(not plan.get('deferred_changes'))
    changes = plan.get('resource_changes', [])
    require(isinstance(changes, list))
    counts = {'create': 0, 'update': 0, 'read': 0, 'no-op': 0}
    for resource in changes:
        require(isinstance(resource, dict) and not resource.get('previous_address'))
        change = resource.get('change', {})
        require(not change.get('importing'))
        actions = change.get('actions')
        require(isinstance(actions, list) and len(actions) == 1 and actions[0] in counts)
        counts[actions[0]] += 1
    return counts


def sources(root):
    digest = hashlib.sha256()
    for file in sorted(root.rglob('*')):
        relative = file.relative_to(root)
        if any(part in {'.terraform', '.generated', '__pycache__', 'target'} for part in relative.parts):
            continue
        if file.is_file() and (file.suffix in {'.tf', '.json', '.tpl'} or file.name == '.terraform.lock.hcl'):
            require(not file.is_symlink())
            digest.update(relative.as_posix().encode() + b'\0' + file.read_bytes())
    return digest.hexdigest()


def command(args, data=None, timeout=180):
    result = subprocess.run(args, input=data, capture_output=True, text=True, encoding='utf-8', timeout=timeout)
    if result.returncode:
        raise RuntimeError('Cloud Terraform command failed; native output was omitted')
    return result.stdout.strip()


def check_backend(config, bootstrap, run=command):
    backend, account = config['backend'], config['aws_account_id']
    base = ['aws', 's3api']
    args = ['--bucket', backend['bucket'], '--expected-bucket-owner', account, '--region', backend['region']]
    run(base + ['head-bucket'] + args)
    public = json.loads(run(base + ['get-public-access-block'] + args))['PublicAccessBlockConfiguration']
    require(all(public.get(key) is True for key in ('BlockPublicAcls', 'IgnorePublicAcls', 'BlockPublicPolicy', 'RestrictPublicBuckets')))
    encryption = json.loads(run(base + ['get-bucket-encryption'] + args))['ServerSideEncryptionConfiguration']['Rules']
    require(any(rule.get('ApplyServerSideEncryptionByDefault', {}).get('SSEAlgorithm') in {'AES256', 'aws:kms'} for rule in encryption))
    require(json.loads(run(base + ['get-bucket-versioning'] + args)).get('Status') == 'Enabled')
    objects = json.loads(run(base + ['list-objects-v2'] + args + ['--prefix', backend['key'], '--max-keys', '2', '--no-paginate']))
    exists = any(item.get('Key') == backend['key'] for item in objects.get('Contents', []))
    require(exists or bootstrap)
    require(not bootstrap or not exists)  # Bootstrap is explicit and only for a genuinely new state key.
    if bootstrap:
        history = json.loads(run(base + ['list-object-versions'] + args + ['--prefix', backend['key'], '--max-keys', '2', '--no-paginate']))
        require(not any(item.get('Key') == backend['key'] for item in history.get('Versions', []) + history.get('DeleteMarkers', [])))


def apply(config, commit, bootstrap=False, auth_release=None, run=command):
    component, stack, environment = config['component'], config['stack'], config['environment']
    require(component == ROOT.name and re.fullmatch('[a-f0-9]{40}', commit))
    root = ROOT / validate_config(config, component, stack, environment)
    require(not any((root / name).exists() for name in ('terraform.tfvars', 'terraform.tfvars.json')))
    require(not list(root.glob('*.auto.tfvars')) and not list(root.glob('*.auto.tfvars.json')))
    require(run(['git', '-C', str(ROOT), 'rev-parse', 'HEAD']) == commit)
    relative = root.relative_to(ROOT).as_posix()
    require(not run(['git', '-C', str(ROOT), 'status', '--porcelain', '--untracked-files=all', '--', relative, 'scripts']))
    require(not any(key.startswith(('TF_VAR_', 'TF_CLI_ARGS')) or key == 'TF_DATA_DIR' for key in os.environ))
    require(os.environ.get('TF_WORKSPACE', 'default') == 'default')
    identity = json.loads(run(['aws', 'sts', 'get-caller-identity', '--output', 'json']))
    role_name = config['role_arn'].split(':role/')[1]
    require(identity.get('Account') == config['aws_account_id'] and identity.get('Arn', '').startswith(
        f'arn:aws:sts::{config["aws_account_id"]}:assumed-role/{role_name}/'))
    check_backend(config, bootstrap, run)
    variables = dict(config['variables'])
    auth_inputs = None
    if stack == 'auth':
        from package_cloud_function import package_inputs
        require(auth_release is not None)
        auth_inputs = package_inputs(auth_release, commit)
        variables.update(auth_inputs)
    declared = set()
    for file in root.glob('*.tf'):
        content = file.read_text(encoding='utf-8')
        require(not re.search(r'(?m)^\s*(import|moved|removed)\s*\{', content))
        declared.update(re.findall(r'\bvariable\s+"([A-Za-z0-9_]+)"', content))
    require(set(variables) <= declared)
    initial = sources(root)
    with tempfile.TemporaryDirectory(prefix='oficina-tf-', dir=os.environ.get('RUNNER_TEMP')) as folder:
        temporary = Path(folder)
        backend = temporary / 'backend.json'
        values = temporary / 'inputs.tfvars.json'
        plan = temporary / 'approved.tfplan'
        backend.write_text(json.dumps(config['backend']), encoding='utf-8')
        values.write_text(json.dumps(variables), encoding='utf-8')
        tf = ['terraform', '-chdir=' + str(root)]
        run(tf + ['init', '-input=false', '-no-color', '-lockfile=readonly', '-backend-config=' + str(backend)], timeout=600)
        require(run(tf + ['workspace', 'show']) == 'default')
        run(tf + ['validate', '-no-color'])
        run(tf + ['plan', '-input=false', '-no-color', '-lock-timeout=120s', '-var-file=' + str(values), '-out=' + str(plan)], timeout=1800)
        plan_hash = hashlib.sha256(plan.read_bytes()).hexdigest()
        counts = guard_plan(json.loads(run(tf + ['show', '-json', str(plan)])))
        # The exact saved plan, files and tested artifact remain in this one trusted job.
        require(sources(root) == initial)
        require(values.read_text(encoding='utf-8') == json.dumps(variables))
        require(backend.read_text(encoding='utf-8') == json.dumps(config['backend']))
        require(run(['git', '-C', str(ROOT), 'rev-parse', 'HEAD']) == commit)
        if auth_inputs is not None:
            require(package_inputs(auth_release, commit) == auth_inputs)
        require(hashlib.sha256(plan.read_bytes()).hexdigest() == plan_hash)
        run(tf + ['apply', '-input=false', '-no-color', '-lock-timeout=120s', str(plan)], timeout=1800)
    return {'status': 'applied', 'component': component, 'stack': stack, 'environment': environment,
            'commit': commit, 'source_sha256': initial, 'plan_sha256': plan_hash, 'actions': counts}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--expected-commit', required=True)
    parser.add_argument('--stack', required=True)
    parser.add_argument('--environment', choices=['dev', 'prod'], required=True)
    parser.add_argument('--auth-release-dir', type=Path)
    parser.add_argument('--bootstrap-state', action='store_true')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--validate-only', action='store_true')
    mode.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    try:
        require(args.config.stat().st_size <= 32768 and re.fullmatch('[a-f0-9]{40}', args.expected_commit))
        config = json.loads(args.config.read_text(encoding='utf-8-sig'), object_pairs_hook=unique)
        validate_config(config, ROOT.name, args.stack, args.environment)
        if args.stack == 'auth':
            from package_cloud_function import package_inputs
            require(args.auth_release_dir is not None)
            package_inputs(args.auth_release_dir, args.expected_commit)
        if args.validate_only:
            print('Cloud Terraform inputs validated offline; no AWS or Terraform commands executed.')
            return
        report = apply(config, args.expected_commit, args.bootstrap_state, args.auth_release_dir)
        output = ROOT / ('target/cloud-terraform-' + args.stack + '-summary.json')
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        print('Guarded saved plan applied; only the sanitized summary is published.')
    except Exception:
        raise SystemExit('Cloud Terraform refused or failed; configuration, state, plans and native output were omitted.')


if __name__ == '__main__':
    main()
