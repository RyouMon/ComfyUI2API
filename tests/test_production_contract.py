import asyncio
import base64
import io
import json
import time
from pathlib import Path
import httpx
import pytest
from PIL import Image, PngImagePlugin
from fastapi.testclient import TestClient
from test_gateway import make_settings
from media_gateway.main import create_app
from media_gateway.guides import bundle

class ImageBackend:
    def __init__(self):
        self.jobs = {}
        self.png_outputs = {}
        self.cancelled = []
        self.block = False
    async def __call__(self, request):
        path = request.url.path
        if path == "/system_stats": return httpx.Response(200, json={"system": {}, "devices": []})
        if path == "/prompt":
            data = json.loads(request.content)
            self.jobs[data["prompt_id"]] = data["prompt"]
            return httpx.Response(200, json={"prompt_id": data["prompt_id"]})
        if path.startswith("/history/"):
            pid = path.split("/")[-1]
            if self.block or pid in self.cancelled: return httpx.Response(200, json={})
            return httpx.Response(200, json={pid: {"status": {"completed": True, "status_str": "success"}, "outputs": {"2": {"images": [{"filename": pid + ".png", "subfolder": "", "type": "output"}]}, "preview": {"images": [{"filename": "unrelated.png"}]}}}})
        if path == "/view":
            pid = Path(request.url.params["filename"]).stem
            metadata = PngImagePlugin.PngInfo()
            metadata.add_text("prompt", json.dumps(self.jobs[pid]))
            out = io.BytesIO()
            Image.new("RGB", (64, 64), "teal").save(out, format="PNG", pnginfo=metadata)
            self.png_outputs[pid] = out.getvalue()
            return httpx.Response(200, content=self.png_outputs[pid], headers={"content-type": "image/png"})
        if path.startswith("/api/jobs/"):
            self.cancelled.append(path.split("/")[3]); return httpx.Response(200, json={"cancelled": True})
        if path == "/queue":
            return httpx.Response(200, json={"queue_running": [[1,k,{}] for k in self.jobs if k not in self.cancelled], "queue_pending": []})
        if path == "/upload/image":return httpx.Response(200,json={"name":"ref.png","subfolder":"test","type":"input"})
        return httpx.Response(404)

@pytest.fixture
def service(tmp_path):
    backend=ImageBackend()
    app=create_app(make_settings(tmp_path), httpx.MockTransport(backend))
    with TestClient(app) as client:
        # Isolated unit-test fixtures, never production registration.
        graph={"1":{"class_type":"EmptyImage","inputs":{"width":64,"height":64,"prompt":"","seed":0}},"2":{"class_type":"SaveImage","inputs":{"images":["1",0],"filename_prefix":"test"}}}
        model={"id":"test-image","name":"Test image","enabled":True,"context_ir_enabled":False,"config_json":{"media_type":"image","generation":{"modes":["text"],"resolutions":["custom"],"custom_dimensions":{"min":16,"max":1024,"step":16},"defaults":{"mode":"text","resolution":"custom","ratio":"1:1"}}},"workflows":[{"id":"default","name":"default","api_json":graph,"comfyui_url":"http://mock-comfy","output_node_id":"2","input_bindings":[{"key":"seed","node_id":"1","field":"seed"},{"key":"prompt","node_id":"1","field":"prompt"},{"key":"width","node_id":"1","field":"width"},{"key":"height","node_id":"1","field":"height"}],"enabled":True}]}
        app.state.admin.upsert("video_models",model)
        yield client,backend,app

def body(**patch):return {"model":"test-image","prompt":"a blue vase","resolution":"custom","width":64,"height":64,**patch}

def wait(client,tid):
    for _ in range(100):
        result=client.get('/v1/tasks/'+tid)
        assert result.status_code==200,result.text
        task=result.json()
        if task['status'] in ('completed','failed','cancelled'): return task
        time.sleep(.03)
    raise AssertionError(task)

def test_exact_n_outputs_idempotency_and_deletion(service):
    client,backend,app=service
    request=body(n=2,output_format="webp",metadata={"session_id":"session-a"})
    accepted=client.post('/v1/images/generations',json=request,headers={"Idempotency-Key":"one"})
    assert accepted.status_code==202,accepted.text
    tid=accepted.json()['id']
    task=wait(client,tid)
    assert task['status']=='completed',task
    assert len(task['outputs'])==2
    assert len(backend.jobs)==2
    assert task['version']>accepted.json()['version']
    for output in task['outputs']:
        result=client.get(output['url'])
        assert result.headers['content-type']=='image/webp'
        assert Image.open(io.BytesIO(result.content)).size==(64,64)
    replay=client.post('/v1/images/generations',json=request,headers={"Idempotency-Key":"one"})
    assert replay.status_code==200 and replay.json()['id']==tid
    assert client.post('/v1/images/generations',json=body(prompt='changed'),headers={"Idempotency-Key":"one"}).status_code==409
    detail=client.get('/v1/tasks/'+tid+'/details')
    assert detail.status_code==200,detail.text
    assert {k:v for k,v in detail.json()['original_request'].items() if v is not None}==request|{'images':[],'parameters':{}}
    assert len(client.get('/v1/tasks?session_id=session-a').json()['data'])==1
    assert len(client.get('/v1/tasks?session_id=session-b').json()['data'])==0
    assert client.delete('/v1/tasks/'+tid).status_code==204
    assert client.get('/v1/tasks/'+tid).status_code==404
    assert client.post('/v1/images/generations',json=request,headers={"Idempotency-Key":"one"}).status_code==410

def test_failed_preparation_is_durable(service):
    client,backend,app=service
    profile=app.state.admin.get_with_secrets('video_models','test-image')
    profile['config_json']['generation'].update(modes=['text','reference'],max_images=1)
    app.state.admin.upsert('video_models',profile,'test-image')
    result=client.post('/v1/images/generations',json=body(images=[{'url':'data:image/png;base64,eA=='}]),headers={'Idempotency-Key':'bad-media'})
    assert result.status_code==202,result.text
    # Decoding and media validation must fail after durable acceptance, before submission.
    task=wait(client,result.json()['id'])
    assert task['status']=='failed',task
    assert client.get('/v1/tasks').json()['data'][0]['id']==task['id']

def test_explicit_cancel_is_targeted_and_disconnect_does_not_cancel(service):
    client,backend,app=service;backend.block=True
    one=client.post('/v1/images/generations',json=body(),headers={'Idempotency-Key':'active'}).json()['id']
    for _ in range(100):
        if backend.jobs:break
        time.sleep(.02)
    two=client.post('/v1/images/generations',json=body(),headers={'Idempotency-Key':'queued'}).json()['id']
    for _ in range(3):client.get('/v1/tasks/'+one+'/details')
    assert client.get('/v1/tasks/'+one).json()['status']=='running'
    assert not backend.cancelled
    assert client.delete('/v1/tasks/'+one).status_code==409
    assert client.post('/v1/tasks/'+two+'/cancel').json()['status']=='cancelled'
    assert not backend.cancelled
    result=client.post('/v1/tasks/'+one+'/cancel')
    assert result.json()['status']=='cancelled',result.text
    assert backend.cancelled==list(backend.jobs)

def test_guide_isolation_and_mode_selection(service):
    _,_,app=service;admin=app.state.admin
    for name in ['a','b']:
        admin.upsert('model_guides',{'id':name,'name':name,'system_prompt':name,'skills_json':[{'id':name+'-text','name':'text','content':name+' text only','modes':['text'],'enabled':True},{'id':name+'-edit','name':'edit','content':name+' edit only','modes':['reference'],'enabled':True}]})
    system,text,used=bundle(admin,{'config_json':{'guide_id':'a'}},{'generation_mode':'text'})
    assert system=='a' and 'a text only' in text and 'b text' not in text and 'edit only' not in text
    assert used[0]['guide_id']=='a'

def test_schema_and_strict_rejection(service):
    client,_,_=service
    paths=client.get('/openapi.json').json()['paths']
    assert '/v1/images/generations' in paths and '/v1/videos/generations' in paths
    assert 'delete' in paths['/v1/tasks/{task_id}']
    assert '/v1/videos' not in paths
    assert client.post('/v1/images/generations',json=body()).status_code==422
    assert client.post('/v1/images/generations',json=body(parameters={'unbound':1}),headers={'Idempotency-Key':'invalid'}).status_code==422
    assert client.get('/v1/models').status_code==200


def test_reuses_gateway_output_without_loopback_download(service):
    client,backend,app=service
    profile=app.state.admin.get_with_secrets('video_models','test-image')
    profile['config_json']['generation'].update(modes=['text','reference'],max_images=1)
    app.state.admin.upsert('video_models',profile,'test-image')
    first=client.post('/v1/images/generations',json=body(),headers={'Idempotency-Key':'reuse-source'}).json()['id']
    output=wait(client,first)['outputs'][0]
    response=client.post('/v1/images/generations',json=body(images=[{'url':'http://testserver'+output['url']}]),headers={'Idempotency-Key':'reuse-target'})
    assert response.status_code==202,response.text
    task=wait(client,response.json()['id'])
    assert task['status']=='completed',task
    detail=client.get('/v1/tasks/'+task['id']+'/details').json()
    assert client.get(detail['inputs'][0]['url']).content==client.get(output['url']).content


def test_details_recover_visual_observations_after_ir_failure(service):
    client,backend,app=service
    tid=client.post('/v1/images/generations',json=body(),headers={'Idempotency-Key':'observations'}).json()['id']
    wait(client,tid)
    folder=app.state.settings.task_dir(tid)/'understanding'
    folder.mkdir(exist_ok=True)
    (folder/'manifest.json').write_text(json.dumps({'status':'complete','assets':[
        {'id':'image-1','status':'complete','visual':{'description':'orange fox','uncertainties':[]}},
        {'id':'video-1','status':'complete','visual_pages':[{'description':'static camera','uncertainties':[]}],'sampling':{'sampled_not_every_frame':True}},
        {'id':'audio-1','status':'skipped','audio':{'status':'skipped','limitations':'audio understanding disabled'}}
    ]}),encoding='utf8')
    detail=client.get('/v1/tasks/'+tid+'/details').json()
    observations=detail['context_ir']['media_observations']
    assert len(observations)==3
    assert observations[0]['summary']=='orange fox'
    assert observations[1]['summary']=='static camera' and observations[1]['limitations']
    assert observations[2]['status']=='skipped' and observations[2]['limitations']


def test_admin_image_results_preserve_all_typed_outputs(service):
    client, _, _ = service
    accepted = client.post('/v1/images/generations', json=body(n=2), headers={'Idempotency-Key': 'audit-images'})
    assert accepted.status_code == 202, accepted.text
    tid = accepted.json()['id']
    task = wait(client, tid)
    assert task['status'] == 'completed', task
    detail = client.get(f'/admin/tasks/{tid}/detail').json()
    assert 'video_url' not in detail['task']
    expected = [{k: v for k, v in output.items() if v is not None} for output in task['outputs']]
    assert detail['task']['outputs'] == expected
    assert len(detail['task']['outputs']) == 2
    assert client.get('/admin/requests/' + detail['id']).json()['task']['outputs'] == expected
    for output in detail['task']['outputs']:
        assert output['type'] == 'image'
        assert 'path' not in output
        response = client.get(output['url'], params={'download': 'true'})
        assert response.status_code == 200
        assert response.headers['content-type'] == 'image/png'
        assert 'attachment;' in response.headers['content-disposition']
        assert Image.open(io.BytesIO(response.content)).size == (64, 64)


@pytest.mark.parametrize("fmt", ["png", "webp"])
def test_downloaded_images_keep_each_submitted_prompt(service, fmt):
    client, backend, _ = service
    accepted = client.post('/v1/images/generations', json=body(seed=41, n=2, output_format=fmt),
                           headers={'Idempotency-Key': 'metadata-' + fmt})
    assert accepted.status_code == 202, accepted.text
    task = wait(client, accepted.json()['id'])
    assert task['status'] == 'completed', task
    assert len(task['outputs']) == len(backend.jobs) == 2
    for index, (asset, (pid, graph)) in enumerate(zip(task['outputs'], backend.jobs.items())):
        raw = client.get(asset['url'], params={'download': 'true'}).content
        assert len(raw) == asset['size_bytes']
        with Image.open(io.BytesIO(raw)) as image:
            if fmt == 'png':
                assert raw == backend.png_outputs[pid]
                prompt = json.loads(image.info['prompt'])
            else:
                label, text = image.getexif()[0x0110].split(':', 1)
                assert label == 'prompt'
                prompt = json.loads(text)
        assert prompt == graph
        assert prompt['1']['inputs']['seed'] == asset['seed'] == 41 + index


def test_admin_legacy_video_result_uses_task_output_endpoint(tmp_path):
    from media_gateway.audit import enrich_detail
    detail = enrich_detail({'task_id': 'vid_old', 'task': {
        'status': 'completed', 'video_path': '/data/tasks/vid_old/video.mp4',
        'output': {'filename': 'video.mp4'},
    }}, tmp_path)
    output = detail['task']['outputs'][0]
    assert output['type'] == 'video'
    assert output['mime_type'] == 'video/mp4'
    assert output['url'] == '/v1/tasks/vid_old/outputs/output-1'
    assert not enrich_detail({'task_id': 'tsk_empty', 'task': {'status': 'failed'}}, tmp_path)['task']['outputs']


def test_seed_defaults_preserves_config_after_default_model_removed(service):
    _, _, app = service
    admin = app.state.admin
    admin.connection.execute("DELETE FROM video_models WHERE id = 'minimaxh3'")
    admin.connection.commit()
    before = admin.connection.execute('SELECT * FROM video_models ORDER BY id').fetchall()
    admin.seed_defaults(app.state.settings)
    assert admin.connection.execute('SELECT * FROM video_models ORDER BY id').fetchall() == before
