#!/usr/bin/env python3
"""Offline contract checks for the local three-node lab; no cluster needed."""
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
ENVS = ('dev', 'staging', 'prod')
TAG = '123456789-1'


def render(chart, values=None, extra=()):
    command = ['helm', 'template', chart, str(ROOT / f'charts/{chart}')]
    if values:
        command += ['-f', str(ROOT / values)]
    command += list(extra)
    result = subprocess.run(command, text=True, capture_output=True)
    return result


def docs_of(result):
    assert result.returncode == 0, result.stderr
    return [d for d in yaml.safe_load_all(result.stdout) if d]


def find(docs, kind, name=None):
    matches = [d for d in docs if d['kind'] == kind
               and (name is None or d['metadata']['name'] == name)]
    assert matches, f'missing {kind} {name or ""}'
    return matches[0]


def pod_spec(doc):
    return doc['spec']['template']['spec']


def assert_pinned(spec, env):
    assert spec['nodeSelector'] == {'deal-engine.io/env': env}, spec.get('nodeSelector')
    assert {'key': 'deal-engine.io/env', 'operator': 'Equal', 'value': env,
            'effect': 'NoSchedule'} in spec['tolerations'], spec.get('tolerations')


# AWS dev keeps its digest contract and gains no scheduling or hooks.
aws = docs_of(render('backend', 'environments/dev/values.yaml'))
aws_spec = pod_spec(find(aws, 'Deployment'))
assert '@sha256:' in aws_spec['containers'][0]['image']
assert 'nodeSelector' not in aws_spec
assert not [d for d in aws if d['kind'] == 'Job']

# Neither a tag nor a digest is still rejected.
empty = render('backend', extra=['--set', 'image.repository=r',
                                 '--set', 'existingSecret=s'])
assert empty.returncode != 0 and 'image.tag or image.digest is required' in empty.stderr

for env in ENVS:
    tag_args = ['--set', f'image.tag={TAG}']
    backend = docs_of(render('backend', f'environments/local/{env}/backend-values.yaml', tag_args))
    deployment = find(backend, 'Deployment')
    spec = pod_spec(deployment)
    container = spec['containers'][0]
    assert container['image'].endswith(f'/deal-engine/backend:{TAG}'), container['image']
    assert container['imagePullPolicy'] == 'Never'
    assert {'name': 'ENABLE_LOCAL_SETUP', 'value': 'true'} in container['env']
    assert_pinned(spec, env)

    job = find(backend, 'Job')
    hooks = job['metadata']['annotations']
    assert hooks['argocd.argoproj.io/hook'] == 'PreSync'
    assert hooks['argocd.argoproj.io/hook-delete-policy'] == 'BeforeHookCreation'
    assert_pinned(pod_spec(job), env)
    migrations = find(backend, 'ConfigMap', 'backend-migrations')
    assert migrations['metadata']['annotations']['argocd.argoproj.io/hook'] == 'PreSync'
    assert set(migrations['data']) == {'001_tickets.sql', '002_admin.sql'}
    for name, sql in migrations['data'].items():
        source = (ROOT.parent / 'backend' / name)
        if source.exists():
            assert sql == source.read_text(), f'{name} drifted from backend/'
        assert 'IF NOT EXISTS' in sql

    frontend = docs_of(render('frontend', f'environments/local/{env}/frontend-values.yaml', tag_args))
    fspec = pod_spec(find(frontend, 'Deployment'))
    assert fspec['containers'][0]['image'].endswith(f'/deal-engine/frontend:{TAG}')
    assert_pinned(fspec, env)

    postgres = docs_of(render('postgres', f'environments/local/{env}/postgres-values.yaml'))
    sts = find(postgres, 'StatefulSet')
    assert_pinned(pod_spec(sts), env)
    assert sts['spec']['volumeClaimTemplates'][0]['spec']['resources']['requests']['storage']
    assert find(postgres, 'Service')['spec']['clusterIP'] == 'None'

    app = yaml.safe_load((ROOT / f'applications/local-postgres-{env}.yaml').read_text())
    assert app['spec']['destination']['namespace'] == f'backend-{env}'

print('PASS: AWS digest unchanged; local tag images; env pinning; PreSync migrations; postgres per env')
