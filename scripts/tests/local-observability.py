#!/usr/bin/env python3
"""Offline local observability contract checks; no cluster or image pulls."""
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def render(env=None):
    command = ['helm', 'template', 'backend', str(ROOT / 'charts/backend')]
    if env:
        command += ['-f', str(ROOT / f'environments/local/{env}/backend-values.yaml')]
    command += ['--set', 'image.repository=example.invalid/backend',
                '--set', 'image.digest=sha256:' + 'a' * 64,
                '--set', 'existingSecret=offline-placeholder']
    return list(yaml.safe_load_all(subprocess.check_output(command, text=True)))


def resource(docs, kind):
    return next(d for d in docs if d and d['kind'] == kind)


assert 'annotations' not in resource(render(), 'Service')['metadata']
for env in ('dev', 'staging', 'prod'):
    docs = render(env)
    service = resource(docs, 'Service')
    assert service['metadata']['annotations'] == {
        'prometheus.io/scrape': 'true', 'prometheus.io/path': '/metrics',
        'prometheus.io/port': '80'}
    assert service['spec']['ports'][0]['targetPort'] == 'http'
    deployment = resource(docs, 'Deployment')
    ports = deployment['spec']['template']['spec']['containers'][0]['ports']
    assert {'name': 'http', 'containerPort': 8080} in ports

stack = list(yaml.safe_load_all(
    (ROOT / 'bootstrap/local/observability/stack.yaml').read_text()))
config = yaml.safe_load(resource(stack, 'ConfigMap')['data']['prometheus.yml'])
job = config['scrape_configs'][0]
assert job['kubernetes_sd_configs'][0]['namespaces']['names'] == [
    'backend-dev', 'backend-staging', 'backend-prod']
assert any(r.get('target_label') == 'environment' for r in job['relabel_configs'])
logs = list(yaml.safe_load_all(
    (ROOT / 'bootstrap/local/observability/logs.yaml').read_text()))
for doc in stack + logs:
    if doc['kind'] == 'Service':
        assert doc['spec'].get('type', 'ClusterIP') == 'ClusterIP'
    if doc['kind'] == 'ConfigMap' and 'loki.yaml' in doc['data']:
        yaml.safe_load(doc['data']['loki.yaml'])
collector = next(d for d in logs if d['kind'] == 'ConfigMap'
                 and d['metadata']['name'] == 'fluent-bit')['data']['fluent-bit.conf']
assert 'Regex filename _(backend|frontend)-(dev|staging|prod)_' in collector
assert 'Host loki.observability.svc.cluster.local' in collector
for doc in stack + logs:
    if doc['kind'] == 'Deployment':
        spec = doc['spec']['template']['spec']
        assert spec['nodeSelector'] == {'node-role.kubernetes.io/control-plane': ''}, doc['metadata']['name']
        assert {'key': 'node-role.kubernetes.io/control-plane', 'operator': 'Exists',
                'effect': 'NoSchedule'} in spec['tolerations'], doc['metadata']['name']
print('PASS: defaults off; three local scrapes; endpoint wiring; log routing; private services')
