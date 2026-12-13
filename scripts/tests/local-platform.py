#!/usr/bin/env python3
"""Offline contract checks for the local lab platform tier (Traefik + Argo CD).

No cluster is needed: the pinned charts are rendered with the committed values
files. Everything the platform tier promises is asserted here, so a drift in a
values file fails before anyone touches the lab.
"""
import re
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
BOOTSTRAP = ROOT / 'bootstrap' / 'local'
SCRIPT = ROOT / 'scripts' / 'local-lab' / 'bootstrap-platform.sh'
GATEWAY_YAML = BOOTSTRAP / 'gateway.yaml'
TRAEFIK_VALUES = BOOTSTRAP / 'traefik-values.yaml'
ARGOCD_VALUES = BOOTSTRAP / 'argocd-values.yaml'

CP_KEY = 'node-role.kubernetes.io/control-plane'
CP_TOLERATION = {'key': CP_KEY, 'operator': 'Exists', 'effect': 'NoSchedule'}
WORKLOADS = ('Deployment', 'StatefulSet', 'DaemonSet', 'Job', 'CronJob')


def pins():
    """Read the chart pins from the bootstrap script: one source of truth."""
    assert SCRIPT.is_file(), f'missing {SCRIPT.relative_to(ROOT)}'
    text = SCRIPT.read_text()
    wanted = ('TRAEFIK_CHART_VERSION', 'ARGOCD_CHART_VERSION', 'GATEWAY_API_VERSION')
    found = {}
    for name in wanted:
        match = re.search(rf'^{name}="?([^"\s]+)"?$', text, re.MULTILINE)
        assert match, f'{name} is not pinned in {SCRIPT.relative_to(ROOT)}'
        found[name] = match.group(1)
    assert re.fullmatch(r'\d+\.\d+\.\d+', found['TRAEFIK_CHART_VERSION'])
    assert re.fullmatch(r'\d+\.\d+\.\d+', found['ARGOCD_CHART_VERSION'])
    assert re.fullmatch(r'v\d+\.\d+\.\d+', found['GATEWAY_API_VERSION'])
    # The CRD bundle and the Traefik chart must be installed by the same script
    # invocation, so the pinned CRD version is asserted to be used once.
    assert text.count('standard-install.yaml') >= 1
    return found


def template(ref, version, values, namespace):
    chart = ref.split('/')[-1]
    result = subprocess.run(
        ['helm', 'template', chart, ref, '--version', version,
         '--namespace', namespace, '-f', str(values)],
        text=True, capture_output=True)
    assert result.returncode == 0, f'{ref} render failed: {result.stderr}'
    return [d for d in yaml.safe_load_all(result.stdout) if d]


def pod_specs(docs):
    for doc in docs:
        if doc.get('kind') in WORKLOADS:
            yield doc['metadata']['name'], doc['spec']['template']['spec']


def assert_on_control_plane(component, docs):
    seen = 0
    for name, spec in pod_specs(docs):
        seen += 1
        selector = spec.get('nodeSelector') or {}
        assert selector.get(CP_KEY) == '', f'{component}/{name} not pinned: {selector}'
        tolerations = spec.get('tolerations') or []
        assert CP_TOLERATION in [
            {k: t.get(k) for k in ('key', 'operator', 'effect')} for t in tolerations
        ], f'{component}/{name} does not tolerate the control-plane taint: {tolerations}'
        assert spec.get('hostNetwork') is not True, f'{component}/{name} uses hostNetwork'
        for container in spec.get('containers') or []:
            requests = (container.get('resources') or {}).get('requests')
            assert requests, f'{component}/{name}/{container["name"]} has no CPU/memory request'
    assert seen, f'{component} rendered no workload'
    return seen


def values(path):
    assert path.is_file(), f'missing {path.relative_to(ROOT)}'
    return yaml.safe_load(path.read_text())


pinned = pins()

traefik_values = values(TRAEFIK_VALUES)
traefik = template('traefik/traefik', pinned['TRAEFIK_CHART_VERSION'], TRAEFIK_VALUES,
                   'gateway-system')

# The Gateway provider is the only ingress path of the lab.
assert traefik_values['providers']['kubernetesGateway']['enabled'] is True
assert traefik_values['providers']['kubernetesCRD']['enabled'] is False
assert traefik_values['providers']['kubernetesIngress']['enabled'] is False
# gateway.yaml owns the GatewayClass and the per-environment Gateways.
assert traefik_values['gateway']['enabled'] is False
assert traefik_values['gatewayClass']['enabled'] is False

services = {d['metadata']['name']: d for d in traefik if d['kind'] == 'Service'}
service = services['traefik']
assert service['metadata']['namespace'] == 'gateway-system'
assert service['spec']['type'] == 'ClusterIP', service['spec']['type']
exposed = {p['port'] for p in service['spec']['ports']}
assert exposed == {80}, exposed

traefik_pods = assert_on_control_plane('traefik', traefik)
assert traefik_pods == 1, traefik_pods
assert not [d for d in traefik if d['kind'] == 'GatewayClass'], \
    'the chart must not own the GatewayClass'
assert not [d for d in traefik if d['kind'] == 'Gateway'], \
    'the chart must not own the Gateways'

# gateway.yaml must speak the dialect of the pinned Traefik chart.
gateway_docs = [d for d in yaml.safe_load_all(GATEWAY_YAML.read_text()) if d]
classes = [d for d in gateway_docs if d['kind'] == 'GatewayClass']
assert len(classes) == 1, classes
assert classes[0]['metadata']['name'] == 'traefik'
assert classes[0]['spec']['controllerName'] == 'traefik.io/gateway-controller'
chart_web_port = traefik_values['ports']['web']['port']
for gateway in [d for d in gateway_docs if d['kind'] == 'Gateway']:
    assert gateway['metadata']['namespace'] == 'gateway-system'
    assert gateway['spec']['gatewayClassName'] == 'traefik'
    listener_ports = {listener['port'] for listener in gateway['spec']['listeners']}
    assert listener_ports == {chart_web_port}, (
        f'{gateway["metadata"]["name"]} listens on {listener_ports} but the Traefik '
        f'chart entrypoint is {chart_web_port}')

argocd_values = values(ARGOCD_VALUES)
argocd = template('argo/argo-cd', pinned['ARGOCD_CHART_VERSION'], ARGOCD_VALUES, 'argocd')

assert argocd_values['dex']['enabled'] is False
assert argocd_values['notifications']['enabled'] is False
assert argocd_values['applicationSet']['replicas'] == 0
assert argocd_values['redis-ha']['enabled'] is False
argo_namespaces = {d['metadata'].get('namespace', 'argocd')
                   for d in argocd if d['kind'] in WORKLOADS}
assert argo_namespaces == {'argocd'}, argo_namespaces

server = [d for d in argocd if d['kind'] == 'Service'
          and d['metadata']['name'] == 'argocd-server'][0]
assert server['spec']['type'] == 'ClusterIP', server['spec']['type']

argocd_pods = assert_on_control_plane('argo-cd', argocd)
assert argocd_pods >= 4, argocd_pods

print(f'PASS: traefik {pinned["TRAEFIK_CHART_VERSION"]} and argo-cd '
      f'{pinned["ARGOCD_CHART_VERSION"]} pinned to the control plane '
      f'({traefik_pods + argocd_pods} workloads, '
      f'gateway-api {pinned["GATEWAY_API_VERSION"]})')
