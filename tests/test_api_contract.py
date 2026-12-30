"""The draft contract is executable validation metadata, never a worker API."""
import copy
import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import TypeAdapter, ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from comfyui2api_contract.api import app
from comfyui2api_contract import examples as ex
from comfyui2api_contract.models import ImageGenerationRequest, VideoGenerationRequest, Task, TaskDetails, ModelList


@pytest.mark.parametrize('example', ex.VIDEO_EXAMPLES.values(), ids=list(ex.VIDEO_EXAMPLES))
def test_video_examples_are_valid(example):
    request = VideoGenerationRequest.model_validate(example['value'])
    assert request.content


@pytest.mark.parametrize('example', ex.IMAGE_EXAMPLES.values(), ids=list(ex.IMAGE_EXAMPLES))
def test_image_examples_are_valid(example):
    ImageGenerationRequest.model_validate(example['value'])


@pytest.mark.parametrize('model,base,key,value', [
    (ImageGenerationRequest, ex.IMAGE_EXAMPLES['text']['value'], 'stream', False),
    (ImageGenerationRequest, ex.IMAGE_EXAMPLES['text']['value'], 'watermark', False),
    (VideoGenerationRequest, ex.VIDEO_EXAMPLES['text']['value'], 'seconds', 1),
    (VideoGenerationRequest, ex.VIDEO_EXAMPLES['text']['value'], 'generateAudio', True),
    (VideoGenerationRequest, ex.VIDEO_EXAMPLES['text']['value'], 'other', {}),
    (VideoGenerationRequest, ex.VIDEO_EXAMPLES['text']['value'], 'duration', 1.5),
    (VideoGenerationRequest, ex.VIDEO_EXAMPLES['text']['value'], 'duration', True),
    (ImageGenerationRequest, ex.IMAGE_EXAMPLES['text']['value'], 'n', 0),
    (ImageGenerationRequest, ex.IMAGE_EXAMPLES['text']['value'], 'seed', -1),
    (ImageGenerationRequest, ex.IMAGE_EXAMPLES['text']['value'], 'seed', 9007199254740992),
])
def test_unsupported_fields_and_values_rejected(model, base, key, value):
    with pytest.raises(ValidationError):
        model.model_validate({**base, key: value})


@pytest.mark.parametrize('content', [
    [], [ex.text('   ')], [ex.text('a'), ex.text('b')],
    [ex.picture('first', 'first_frame')],
    [ex.text('a'), ex.picture('a', 'first_frame'), ex.picture('b', 'first_frame')],
    [ex.text('a'), ex.picture('a', 'last_frame'), ex.picture('b')],
    [ex.text('a'), {'type':'image_url','image_url':{'url':'file:///C:/image.png'},'role':'reference_image'}],
    [ex.text('a'), {'type':'image_url','image_url':{'url':'data:audio/wav;base64,YQ=='},'role':'reference_image'}],
])
def test_video_content_invariants(content):
    with pytest.raises(ValidationError):
        VideoGenerationRequest.model_validate({'model':'minimaxh3','content':content})


def test_last_frame_without_first_is_preserved():
    req = VideoGenerationRequest.model_validate(ex.VIDEO_EXAMPLES['last_frame']['value'])
    assert req.inferred_mode() == 'last_frame'
    with pytest.raises(ValidationError):
        VideoGenerationRequest.model_validate({**ex.VIDEO_EXAMPLES['last_frame']['value'], 'mode':'first_frame'})


@pytest.mark.parametrize('extra', [
    {'width':1024}, {'width':1024,'height':1024},
    {'resolution':'custom'}, {'width':1024,'height':1024,'resolution':'custom','ratio':'1:1'},
])
def test_ambiguous_dimensions_rejected(extra):
    with pytest.raises(ValidationError):
        ImageGenerationRequest.model_validate({'model':'example-image','prompt':'a',**extra})


def test_mask_requires_one_source():
    with pytest.raises(ValidationError):
        ImageGenerationRequest.model_validate({'model':'example-image','prompt':'a','mask':{'url':'https://example.com/mask.png'}})


def test_declared_generic_limits_do_not_replace_model_capabilities():
    # The generic protocol does not claim every model has H3's <=15s or n<=4 limits.
    req = VideoGenerationRequest.model_validate({'model':'future-model','content':[ex.text('a')],'duration':30})
    assert req.duration == 30
    audio_only = VideoGenerationRequest.model_validate({
        'model':'magi-2','content':[ex.text('a'), {'type':'audio_url','audio_url':{'url':'https://example.com/a.wav'},'role':'reference_audio'}]
    })
    assert audio_only.inferred_mode() == 'reference'
    assert ex.H3_CAPS['duration'] == {'min':1,'max':15,'step':1,'default':1}
    assert '360P' in ex.H3_CAPS['resolutions']


@pytest.mark.parametrize('task', [ex.QUEUED_TASK, ex.IMAGE_QUEUED, ex.COMPLETED_TASK, ex.IMAGE_COMPLETED, ex.CANCELLING_TASK, ex.CANCELLED_TASK, ex.PARTIAL_FAILURE])
def test_task_examples(task):
    Task.model_validate(task)


def test_details_and_model_examples():
    TaskDetails.model_validate(ex.TASK_DETAILS)
    ModelList.model_validate({'data':[ex.VIDEO_MODEL,ex.IMAGE_MODEL]})


def test_schema_routes_and_no_streaming_surface():
    schema = app.openapi()
    methods = {(path,method) for path,item in schema['paths'].items() for method in item}
    assert len(methods) == 11
    assert ('/v1/images/generations','post') in methods
    assert ('/v1/videos/generations','post') in methods
    assert not any('/events' in path or '/v1/videos/{' in path for path,_ in methods)
    assert 'text/event-stream' not in json.dumps(schema)
    for name in ['ImageGenerationRequest','VideoGenerationRequest']:
        properties = schema['components']['schemas'][name]['properties']
        assert not {'stream','watermark','response_format','other'} & set(properties)
        assert schema['components']['schemas'][name]['additionalProperties'] is False
    assert schema['x-preview-only'] is True
    assert set(schema['components']['securitySchemes']) == {'GatewayBearer'}


def test_previews_cannot_execute_even_valid_requests():
    client = TestClient(app)
    for path,data in [('/v1/images/generations',ex.IMAGE_EXAMPLES['text']['value']),('/v1/videos/generations',ex.VIDEO_EXAMPLES['text']['value'])]:
        response = client.post(path,json=data,headers={'Idempotency-Key':'preview-only'})
        assert response.status_code == 501
        assert response.json()['error']['code'] == 'CONTRACT_PREVIEW_ONLY'
    for method,path in [('get','/v1/tasks'),('get','/v1/tasks/tsk_demo'),('get','/v1/tasks/tsk_demo/details'),('post','/v1/tasks/tsk_demo/cancel'),('delete','/v1/tasks/tsk_demo'),('get','/v1/tasks/tsk_demo/inputs/in_1'),('get','/v1/tasks/tsk_demo/outputs/out_1'),('get','/v1/models'),('get','/v1/models/minimaxh3')]:
        assert getattr(client,method)(path).status_code == 501


def test_validation_errors_do_not_echo_media():
    client = TestClient(app)
    payload = {**ex.IMAGE_EXAMPLES['text']['value'], 'watermark':False}
    response = client.post('/v1/images/generations',json=payload,headers={'Idempotency-Key':'test'})
    assert response.status_code == 422
    assert response.json()['error']['code'] == 'VALIDATION_ERROR'
    assert all('input' not in entry for entry in response.json()['error']['details'])
    assert response.headers['X-Request-ID'] == response.json()['request_id']
    assert client.post('/v1/images/generations',json=ex.IMAGE_EXAMPLES['text']['value']).status_code == 422


def test_schema_and_download_are_the_same_document():
    client = TestClient(app)
    schema = client.get('/openapi.json')
    download = client.get('/openapi.json?download=true')
    assert schema.status_code == download.status_code == 200
    assert schema.json() == download.json() == app.openapi()
    assert 'attachment' in download.headers['content-disposition']
    assert '/assets/swagger-ui-bundle.js' in client.get('/docs').text
