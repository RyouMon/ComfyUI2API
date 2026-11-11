import asyncio
import json
import threading
import time
import pytest
from test_production_contract import service, body, wait
from media_gateway.admin_store import AdminStore
from media_gateway.model_variants import variant_id


def setup_ir(app):
    admin = app.state.admin
    for pid in ("cloud", "local-test"):
        admin.upsert("llm_providers", {"id":pid,"name":pid,"model":"test-llm","base_url":"http://unused","enabled":True})
    admin.upsert("model_guides", {"id":"guide","name":"Guide","system_prompt":"Describe the image", "enabled":True})
    profile = admin.get("video_models", "test-image")
    return admin.upsert("video_models", {"context_ir_enabled":True,"ir_provider_ids":["cloud","local-test"],"config_json":{**profile["config_json"],"guide_id":"guide"}}, "test-image")


def test_migration_and_multi_select_validation(service):
    client, _, app = service
    profile = setup_ir(app)
    assert profile["ir_provider_ids"] == ["cloud", "local-test"]
    assert profile["ir_provider_id"] == "cloud"
    for ids in ([], ["missing"], "cloud", [None]):
        response = client.patch('/admin/video-models/test-image', json={"ir_provider_ids":ids})
        assert response.status_code == 422
    assert client.patch('/admin/video-models/test-image',json={"ir_provider_id":"local-test"}).json()["ir_provider_ids"] == ["local-test"]
    admin = app.state.admin
    admin.connection.execute("ALTER TABLE video_models DROP COLUMN ir_provider_ids_json")
    admin.connection.commit()
    restored = AdminStore(admin.path)
    restored.open()
    try:
        assert restored.get('video_models','test-image')['ir_provider_ids'] == ['local-test']
    finally:
        restored.close()


def test_catalog_expands_but_bootstrap_keeps_one_model_and_export_literals(service):
    client, _, app = service
    setup_ir(app)
    models = [m for m in client.get('/v1/models').json()['data'] if m['base_model_id']=='test-image']
    assert len(models) == 2
    assert {m['context_ir']['provider_id'] for m in models} == {'cloud','local-test'}
    assert {m['context_ir']['execution'] for m in models} == {'online','local'}
    assert len([m for m in client.get('/admin/bootstrap').json()['videoModels'] if m['id']=='test-image'])==1
    for m in models:
        assert client.get('/v1/models/'+m['id']).json() == m
    old = client.get('/v1/models/test-image').json()
    assert old['id']=='test-image' and old['context_ir']['provider_id']=='cloud'
    text=client.get('/admin/export/toonflow.ts').text
    literal=text.split('  models: ',1)[1].split(',\n  async generateImage',1)[0]
    assert {m['id'] for m in json.loads(literal) if m['type']=='image'} == {m['id'] for m in models}
    assert 'models: MODEL_IDS.map' not in text
    app.state.admin.upsert('llm_providers',{'enabled':False},'local-test')
    assert client.get('/v1/models/'+variant_id('test-image','local-test')).status_code==404
    assert client.post('/v1/images/generations',json=body(model=variant_id('test-image','local-test')),headers={'Idempotency-Key':'disabled'}).status_code==422
    assert len([m for m in client.get('/v1/models').json()['data'] if m['base_model_id']=='test-image'])==1


def test_queued_jobs_pin_llm_when_model_config_changes(service, monkeypatch):
    client, _, app = service
    setup_ir(app)
    gate = threading.Event()
    seen = []
    async def fake_ir(**kwargs):
        seen.append(kwargs['model']['ir_provider_id'])
        while not gate.is_set(): await asyncio.sleep(.01)
        return {**kwargs['normalized'], 'context_ir_completed':True}, {'provider':kwargs['model']['ir_provider_id']}
    monkeypatch.setattr('media_gateway.tasks.run_image_ir',fake_ir)
    try:
        tasks=[]
        for i, pid in enumerate(('cloud','local-test')):
            mid=variant_id('test-image',pid)
            r=client.post('/v1/images/generations',json=body(model=mid),headers={'Idempotency-Key':'variant-'+str(i)})
            assert r.status_code==202, r.text
            tasks.append(r.json()['id'])
            saved=app.state.manager.get(tasks[-1])['request']
            assert saved['ir_provider_id']==pid
            assert saved['ir_model_snapshot']['ir_provider_id']==pid
            assert saved['model']==mid and saved['base_model_id']=='test-image'
        app.state.admin.upsert('video_models',{'ir_provider_ids':['cloud']},'test-image')
    finally:
        gate.set()
    for task in tasks: assert wait(client,task)['status']=='completed'
    assert sorted(seen)==['cloud','local-test']
    assert len(app.state.manager.get(tasks[1])['output']['assets'])==1


def test_variant_video_acceptance_and_direct_catalog(service,monkeypatch):
    client, _, app = service
    async def hold(*args): pass
    monkeypatch.setattr(app.state.manager,'_process',hold)
    existing=app.state.admin.get('video_models','minimaxh3')
    assert not existing['context_ir_enabled']
    assert client.get('/v1/models/minimaxh3').json()['context_ir']['enabled'] is False
    setup_ir(app)
    app.state.admin.upsert('video_models',{'context_ir_enabled':True,'ir_provider_ids':['cloud','local-test'],'config_json':{**existing['config_json'],'guide_id':'guide'}},'minimaxh3')
    mid=variant_id('minimaxh3','local-test')
    r=client.post('/v1/videos/generations',json={'model':mid,'content':[{'type':'text','text':'a still landscape'}],'duration':1,'resolution':'360P'},headers={'Idempotency-Key':'video-ir'})
    assert r.status_code==202, r.text
    assert app.state.manager.get(r.json()['id'])['request']['ir_provider_id']=='local-test'
    assert len(variant_id('a'*120,'b'*120))==120
