import asyncio
import json
import threading
import time
from dataclasses import replace

import httpx

from test_production_contract import service, body, wait
from media_gateway.instances import check_health
from media_gateway.models import _workflow_items


def create(client, **patch):
    response = client.post('/admin/comfyui-instances', json={
        'id': 'test-instance', 'name': '工作站', 'base_url': 'http://workstation:8188/',
        'comfyui_token': 'test-secret', 'enabled': True, **patch,
    })
    assert response.status_code == 200, response.text
    return response.json()


def test_instance_crud_secrets_references_and_validation(service):
    client, _, app = service
    item = create(client)
    assert item['base_url'] == 'http://workstation:8188'
    assert item['comfyui_token_configured'] and 'comfyui_token' not in item
    assert 'test-secret' not in client.get('/admin/bootstrap').text
    assert client.get('/admin/comfyui-instances/test-instance').json()['models'] == []
    assert client.post('/admin/comfyui-instances', json={'id': item['id']}).status_code == 409
    assert client.patch('/admin/comfyui-instances/missing', json={'name': 'x'}).status_code == 404
    assert client.get('/admin/comfyui-instances/missing').status_code == 404
    for url in ('file:///tmp/test', 'http://user:pass@example.com', 'http://example.com/?token=secret', 'localhost:8188', 'http://example.com:xyz'):
        assert client.patch('/admin/comfyui-instances/test-instance', json={'base_url': url}).status_code == 422
    assert client.patch('/admin/comfyui-instances/test-instance', json={'name': ''}).status_code == 422
    response = client.patch('/admin/comfyui-instances/test-instance', json={'name': '工作站改名', 'comfyui_token': ''})
    assert response.status_code == 200 and response.json()['comfyui_token_configured']
    assert app.state.admin.get_with_secrets('comfyui_instances', item['id'])['comfyui_token'] == 'test-secret'
    client.patch('/admin/comfyui-instances/test-instance', json={'clear_token': True})
    assert app.state.admin.get_with_secrets('comfyui_instances', item['id'])['comfyui_token'] == ''
    old = app.state.admin.get('video_models', 'test-image')['comfyui_instance_id']
    bound = client.patch('/admin/video-models/test-image', json={'comfyui_instance_id': item['id']})
    assert bound.status_code == 200, bound.text
    assert bound.json()['workflows'][0]['comfyui_instance_id'] is None
    assert client.get('/admin/comfyui-instances/test-instance').json()['models'][0]['id'] == 'test-image'
    assert client.delete('/admin/comfyui-instances/test-instance').status_code == 409
    client.patch('/admin/video-models/test-image', json={'comfyui_instance_id': old})
    assert client.delete('/admin/comfyui-instances/test-instance').json()['deleted'] is True


def test_legacy_connections_migrate_once_and_preserve_distinct_workflows(service):
    _, _, app = service
    admin = app.state.admin
    profile = admin.get_with_secrets('video_models', 'test-image')
    workflow = profile['workflows_json'][0]
    legacy = [{**workflow, 'id': 'one', 'comfyui_url': 'http://legacy-one', 'comfyui_token': 'key-one'},
              {**workflow, 'id': 'two', 'comfyui_url': 'http://legacy-two', 'comfyui_token': 'key-two'}]
    for item in legacy:
        item.pop('comfyui_instance_id', None)
    admin.connection.execute("UPDATE video_models SET comfyui_instance_id=NULL,workflows_json=?,comfyui_url='http://legacy-one',comfyui_token='key-one' WHERE id='test-image'", (json.dumps(legacy),))
    admin.connection.commit()
    admin.migrate_instances()
    resolved = admin.get_with_secrets('video_models', 'test-image')
    assert [w['comfyui_url'] for w in resolved['workflows_json']] == ['http://legacy-one', 'http://legacy-two']
    assert [w['comfyui_token'] for w in resolved['workflows_json']] == ['key-one', 'key-two']
    stored = admin.get_raw('video_models', 'test-image')
    assert stored['comfyui_url'] == stored['comfyui_token'] == ''
    assert 'key-one' not in stored['workflows_json'] and 'legacy-one' not in stored['workflows_json']
    assert json.loads(stored['workflows_json'])[0]['comfyui_instance_id'] is None
    assert json.loads(stored['workflows_json'])[1]['comfyui_instance_id']
    before = len(admin.list_comfyui_instances())
    admin.migrate_instances()
    assert len(admin.list_comfyui_instances()) == before
    second_id = resolved['workflows_json'][1]['comfyui_instance_id']
    try:
        admin.delete('comfyui_instances', second_id)
        assert False, 'workflow override must protect the instance'
    except ValueError:
        pass


def test_health_reports_queue_auth_and_protocol_without_leaking(service):
    client, _, app = service
    instance = create(client)
    def backend(request):
        assert request.headers['authorization'] == 'Bearer test-secret'
        if request.url.path == '/system_stats':
            return httpx.Response(200, json={'system': {'comfyui_version': 'test-v1', 'argv': ['--secret', 'never-expose']}, 'devices': [{'name': 'Test GPU', 'type': 'cuda', 'vram_total': 24*1024**3, 'vram_free': 12*1024**3}]})
        return httpx.Response(200, json={'queue_running': [[1, 'private-prompt-id']], 'queue_pending': [[2], [3]]})
    app.state.manager.comfy._transport = httpx.MockTransport(backend)
    result = client.get('/admin/comfyui-instances/test-instance/health')
    assert result.status_code == 200
    assert result.json()['ok'] and result.json()['queue'] == {'running': 1, 'pending': 2}
    assert result.json()['version'] == 'test-v1'
    assert 'never-expose' not in result.text and 'private-prompt-id' not in result.text and 'test-secret' not in result.text
    raw = app.state.admin.get_with_secrets('comfyui_instances', instance['id'])
    auth = asyncio.run(check_health(app.state.settings, httpx.MockTransport(lambda _: httpx.Response(401, text='test-secret')), raw))
    assert not auth['ok'] and auth['code'] == 'COMFYUI_AUTH' and 'test-secret' not in json.dumps(auth)
    bad = asyncio.run(check_health(app.state.settings, httpx.MockTransport(lambda _: httpx.Response(200, json={})), raw))
    assert not bad['ok'] and bad['code'] == 'COMFYUI_PROTOCOL'
    def timeout(_): raise httpx.ConnectTimeout('private-url-token')
    timed = asyncio.run(check_health(app.state.settings, httpx.MockTransport(timeout), raw))
    assert not timed['ok'] and timed['code'] == 'COMFYUI_TIMEOUT'
    assert client.get('/admin/comfyui-instances/missing/health').status_code == 404


def test_health_supports_basic_auth_proxy_and_untrusted_tls(service):
    client, _, app = service
    item = create(client, auth_mode='basic', auth_username='comfyui', proxy_url='http://host.docker.internal:7890', tls_verify=False)
    raw = app.state.admin.get_with_secrets('comfyui_instances', item['id'])
    seen = []

    def backend(request):
        seen.append(request)
        if request.url.path == '/system_stats':
            return httpx.Response(200, json={'system': {'comfyui_version': 'basic-v1'}, 'devices': []})
        return httpx.Response(200, json={'queue_running': [], 'queue_pending': []})

    result = asyncio.run(check_health(app.state.settings, httpx.MockTransport(backend), raw))
    assert result['ok'] and result['version'] == 'basic-v1'
    assert seen and all(request.headers.get('authorization', '').startswith('Basic ') for request in seen)
    assert raw['auth_mode'] == 'basic' and raw['auth_username'] == 'comfyui'
    assert raw['proxy_url'] == 'http://host.docker.internal:7890' and not raw['tls_verify']


def test_accepted_jobs_pin_connection_and_disabled_instance_blocks_new_jobs(service, monkeypatch):
    client, backend, app = service
    create(client)
    client.patch('/admin/video-models/test-image', json={'comfyui_instance_id': 'test-instance'})
    seen = []
    async def transport(request):
        seen.append((request.url.host, request.headers.get('authorization'), request.url.path))
        return await backend(request)
    app.state.manager.comfy._transport = httpx.MockTransport(transport)
    gate = threading.Event()
    process = app.state.manager._process
    async def delayed(task_id):
        while not gate.is_set(): await asyncio.sleep(.01)
        await process(task_id)
    monkeypatch.setattr(app.state.manager, '_process', delayed)
    try:
        response = client.post('/v1/images/generations', json=body(), headers={'Idempotency-Key':'instance-pin'})
        assert response.status_code == 202, response.text
        task_id = response.json()['id']
        stored = app.state.manager.get(task_id)['request']
        assert stored['comfyui_instance_id'] == 'test-instance'
        assert stored['comfyui_url'] == 'http://workstation:8188' and stored['comfyui_token'] == 'test-secret'
        client.patch('/admin/comfyui-instances/test-instance', json={'base_url':'http://moved:8188','comfyui_token':'changed-secret','enabled':False})
        rejected = client.post('/v1/images/generations', json=body(), headers={'Idempotency-Key':'disabled-instance'})
        assert rejected.status_code == 422 and '已停用' in rejected.text
    finally:
        gate.set()
    assert wait(client, task_id)['status'] == 'completed'
    assert seen and all(host == 'workstation' and auth == 'Bearer test-secret' for host, auth, _ in seen)


def test_empty_instance_token_does_not_fall_back_to_environment(service):
    client, _, app = service
    item = create(client, comfyui_token='')
    client.patch('/admin/video-models/test-image', json={'comfyui_instance_id':item['id']})
    settings = replace(app.state.settings, comfyui_bearer_token='environment-secret')
    profile = app.state.admin.get_with_secrets('video_models', 'test-image')
    assert _workflow_items(profile, settings)[0]['comfyui_token'] == ''


def test_cancel_uses_accepted_connection_after_instance_edit(service):
    client, backend, app = service
    create(client)
    client.patch('/admin/video-models/test-image', json={'comfyui_instance_id':'test-instance'})
    seen = []
    backend.block = True
    async def transport(request):
        seen.append((request.url.host, request.headers.get('authorization'), request.url.path))
        return await backend(request)
    app.state.manager.comfy._transport = httpx.MockTransport(transport)
    task_id = client.post('/v1/images/generations', json=body(), headers={'Idempotency-Key':'instance-cancel'}).json()['id']
    for _ in range(100):
        if app.state.manager.get(task_id).get('comfy_prompt_id'): break
        time.sleep(.02)
    assert app.state.manager.get(task_id).get('comfy_prompt_id')
    client.patch('/admin/comfyui-instances/test-instance', json={'base_url':'http://moved:8188','comfyui_token':'new-key'})
    assert client.post('/v1/tasks/'+task_id+'/cancel').status_code == 200
    assert wait(client,task_id)['status'] == 'cancelled'
    cancellation = [entry for entry in seen if entry[2].endswith('/cancel')]
    assert cancellation and all(host=='workstation' and auth=='Bearer test-secret' for host,auth,_ in cancellation)
