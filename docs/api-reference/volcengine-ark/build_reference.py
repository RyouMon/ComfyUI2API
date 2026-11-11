"""Build the explicitly unofficial Ark API reference used for protocol design."""
from pathlib import Path
import json

ROOT = Path(__file__).resolve().parent
DOC = 'https://docs.volcengine.com/docs/ark/'
SOURCES = {
    'images': DOC + 'image-generation-api?lang=zh',
    'create': DOC + 'create-video-generation-task-api?lang=zh',
    'get': DOC + 'get-video-generation-task-api?lang=zh',
    'list': DOC + 'list-video-generation-tasks-api?lang=zh',
    'delete': DOC + 'cancel-or-delete-video-generation-tasks-api?lang=zh',
}

def ref(name): return {'$ref': '#/components/schemas/' + name}
def text(description='', **kw): return {'type': 'string', **({'description': description} if description else {}), **kw}
def integer(description='', **kw): return {'type': 'integer', **({'description': description} if description else {}), **kw}
def boolean(description='', **kw): return {'type': 'boolean', **({'description': description} if description else {}), **kw}
def array(items, description='', **kw): return {'type': 'array', 'items': items, **({'description': description} if description else {}), **kw}
def obj(properties, required=(), description='', **kw):
    return {'type': 'object', 'properties': properties, **({'required': list(required)} if required else {}), **({'description': description} if description else {}), **kw}
def enum(values, description='', **kw): return text(description, enum=values, **kw)
def response(schema, description, example=None):
    body = {'schema': schema}
    if example is not None: body['example'] = example
    return {'description': description, 'content': {'application/json': body}}
def external(key): return {'description': '查看火山方舟官方原文', 'url': SOURCES[key]}
def query(name, schema, description=''):
    return {'name': name, 'in': 'query', 'required': False, 'schema': schema, 'description': description or schema.get('description','')}

S = {}
S['ApiError'] = obj({'error': obj({'code': text('错误码；不要仅靠 HTTP 200 判断业务成功。'), 'message': text('可读错误原因。'), 'param': text('相关参数，可能省略。'), 'type': text('错误类型，可能省略。')}, ['code','message'])}, ['error'])
S['TaskError'] = obj({'code':text('任务失败码。'),'message':text('任务失败原因。')})
S['WebSearchTool'] = obj({'type':enum(['web_search'])}, ['type'], '是否可用取决于模型。')
S['ToolUsage'] = obj({'web_search': integer('实际联网搜索次数。', minimum=0)})
S['ImageUsage'] = obj({'generated_images':integer('成功生成的图片数量。',minimum=0),'input_images':integer('输入图片数量；仅支持的模型返回。',minimum=0),'output_tokens':integer(minimum=0),'total_tokens':integer(minimum=0),'tool_usage':ref('ToolUsage')})
S['BoundingBox'] = obj({k:integer('图层在原图中的像素位置或尺寸。') for k in ['x','y','width','height']})
S['GeneratedImage'] = obj({
    'url':text('response_format=url 时的图片链接，官方链接有效期为 24 小时。',format='uri'),
    'b64_json':text('response_format=b64_json 时的图片字节 Base64。'),
    'size':text('实际像素尺寸。',example='2048x2048'),
    'output_format':enum(['png','jpeg'],'仅支持的模型返回。'),
    'error':ref('TaskError'),
    'z_index':integer('图层顺序；只用于图层拆分。'),
    'name':text('图层名称。'),'description':text('图层内容。'),'bounding_box':ref('BoundingBox'),
}, description='常规出图包含 url 或 b64_json；图层字段只在支持该功能的模型和场景中返回。')
S['ImageGenerationResponse'] = obj({'model':text(),'created':integer('Unix 秒。',format='int64'),'data':array(ref('GeneratedImage')),'tools':array(ref('WebSearchTool')),'usage':ref('ImageUsage'),'error':ref('TaskError')}, ['model','created'])
S['ImageStreamEvent'] = obj({
    'type':enum(['image_generation.partial_succeeded','image_generation.partial_failed','image_generation.completed']),
    'model':text(),'created':integer(format='int64'),'image_index':integer(minimum=0),'url':text(format='uri'),'b64_json':text(),'size':text(),'error':ref('TaskError'),'usage':ref('ImageUsage'),'tools':array(ref('WebSearchTool')),
}, ['type'], 'SSE data 的 JSON 结构；partial_succeeded 携带图片，partial_failed 携带错误，completed 携带整体用量。')
S['ImageGenerationRequest'] = obj({
    'model':text('已开通的图片模型 ID 或推理接入点 ID。', example='YOUR_SEEDREAM_MODEL_ID'),
    'prompt':text('常规生成必填；图层拆分可以省略。'),
    'image':{'description':'参考图片。URL 或 data:image/...;base64,...；图片数量和尺寸上限随模型变化。','oneOf':[text(),array(text())]},
    'size':text('尺寸档位或 WxH。合法档位、总像素和宽高比限制按模型校验，不是所有模型通用的枚举。', example='2048x2048'),
    'response_format':enum(['url','b64_json'],'返回链接或 Base64。',default='url'),
    'stream':boolean('true 返回 SSE；false 返回完整 JSON。支持范围和组图模式限制见官方原文。',default=False),
    'sequential_image_generation':enum(['disabled','auto'],'组图模式，仅支持相应能力的模型。',default='disabled'),
    'sequential_image_generation_options':obj({'max_images':integer('最多生成数，不能当作严格的 n。输入参考图数量与输出图片数合计不超过 15；模型支持范围见原文。',minimum=1,maximum=15,default=15)}),
    'optimize_prompt_options':obj({'mode':enum(['standard','fast'],'fast 并非所有模型支持。',default='standard')}),
    'watermark':boolean('控制输出图中的可见水印。',default=True),
    'output_format':enum(['png','jpeg'],'输出格式，仅支持的模型可设置。',default='jpeg'),
    'background':enum(['opaque','transparent'],'transparent 仅适用于支持的图生图场景，要求单张透明图输入和 PNG 输出。',default='opaque'),
    'layer_decomposition':boolean('支持的模型可将单张图拆为底图及图层。',default=False),
    'tools':array(ref('WebSearchTool'),'模型支持时可启用联网搜索。'),
}, ['model'], '依据当前图片生成文档整理。常规生成需 prompt；图层拆分需一张 image。模型支持范围是条件约束，请结合官方原文。未将旧模型或 SDK 预留字段推定为所有模型可用。')

S['TextContent'] = obj({'type':enum(['text']),'text':text('文本提示词。')}, ['type','text'])
S['ImageContent'] = obj({'type':enum(['image_url']),'image_url':obj({'url':text('公网 URL、data:image/...;base64,... 或支持场景下的 asset:// 素材 ID。')},['url']),'role':enum(['first_frame','last_frame','reference_image'],'首帧模式可省略 role；首尾帧或参考图模式需要明确 role。')}, ['type','image_url'])
S['VideoContent'] = obj({'type':enum(['video_url']),'video_url':obj({'url':text('可访问的视频 URL 或支持的素材 ID；格式、时长和数量上限依模型。')},['url']),'role':enum(['reference_video'])}, ['type','video_url','role'])
S['AudioContent'] = obj({'type':enum(['audio_url']),'audio_url':obj({'url':text('可访问的音频 URL 或支持的素材 ID；格式、时长和数量上限依模型。')},['url']),'role':enum(['reference_audio'])}, ['type','audio_url','role'])
S['DraftContent'] = obj({'type':enum(['draft_task']),'draft_task':obj({'id':text('先前成功生成的 Draft 任务 ID。')},['id'])}, ['type','draft_task'])
S['VideoContentItem'] = {'oneOf':[ref(x) for x in ['TextContent','ImageContent','VideoContent','AudioContent','DraftContent']], 'discriminator':{'propertyName':'type','mapping':{'text':'#/components/schemas/TextContent','image_url':'#/components/schemas/ImageContent','video_url':'#/components/schemas/VideoContent','audio_url':'#/components/schemas/AudioContent','draft_task':'#/components/schemas/DraftContent'}}}
S['VideoGenerationRequest'] = obj({
    'model':text('已开通的视频模型 ID 或推理接入点 ID。',example='YOUR_SEEDANCE_MODEL_ID'),
    'content':array(ref('VideoContentItem'),'有序素材输入。首帧、首尾帧、全模态参考是不同模式，不能任意混搭。',minItems=1),
    'omni_reference_task_type':enum(['auto','reference','edit','extend'],'Seedance 2.5 的全模态任务意图；任务类型仍需和素材、提示词匹配。',default='auto'),
    'resolution':enum(['480p','720p','1080p','4k'],'可选范围按模型变化，不能据此假定某个模型支持全部档位。'),
    'ratio':enum(['16:9','4:3','1:1','3:4','9:16','21:9','adaptive'],'Seedance 2.5 的编辑、延长、首帧及首尾帧场景仅允许 adaptive；其他约束见原文。'),
    'duration':integer('单位秒，按模型约束：2.5 为 4–30 或 -1；2.0 系列为 4–15 或 -1；1.0 pro/fast 为 2–12。2.5 编辑任务仅允许 -1。本地 H3 的 1 秒是我们自己的模型能力。',example=5),
    'frames':integer('仅 1.0 pro/fast；29–289 且为 25+4n。与 duration 同传时 frames 优先。',minimum=29,maximum=289),
    'generate_audio':boolean('生成同步音频；2.0 系列及 2.5 支持。',default=True),
    'watermark':boolean('视频水印。',default=False),
    'output_format':enum(['mp4','mov'],'Seedance 2.5 支持。',default='mp4'),
    'seed':integer('当前文档列为 1.0 pro/fast 参数；-1 为随机。',minimum=-1,maximum=2147483647,default=-1),
    'camera_fixed':boolean('1.0 pro/fast 的镜头提示控制，实际效果不保证。',default=False),
    'return_last_frame':boolean('结果中另返回 JPEG 尾帧链接。',default=False),
    'draft':boolean('Seedance 2.5 样片模式；只支持 480p。',default=False),
    'service_tier':enum(['default','flex'],'flex 只适用于支持它的模型，不等同于本地优先队列。',default='default'),
    'callback_url':text('可选 webhook；服务端向该地址 POST Task 状态。公网方舟无法直接回调用户的 localhost。',format='uri'),
    'execution_expires_after':integer('从创建起算的过期秒数；到期标为 expired。',minimum=3600,maximum=259200,default=172800),
    'priority':integer('同 Endpoint 队列优先级；不能中断 running 任务。',minimum=0,maximum=9,default=0),
    'safety_identifier':text('可选的终端用户标识。'),
    'tools':array(ref('WebSearchTool'),'模型支持时启用。'),
}, ['model','content'], '创建成功只表示已接单。之后用 GET 查询任务并取得 content.video_url；不要把返回 ID 当成已生成视频。')
S['TaskStatus'] = enum(['queued','running','succeeded','failed','cancelled','expired'],'queued 排队；running 运行；succeeded 成功；failed 失败；cancelled 取消；expired 超时。')
S['TaskContent'] = obj({'video_url':text('生成的视频链接，有效期 24 小时。',format='uri'),'last_frame_url':text('return_last_frame=true 时返回。',format='uri')})
S['VideoUsage'] = obj({'completion_tokens':integer(minimum=0),'total_tokens':integer(minimum=0),'tool_usage':ref('ToolUsage')})
S['VideoTask'] = obj({
    'id':text(),'model':text(),'status':ref('TaskStatus'),'content':ref('TaskContent'),'error':ref('TaskError'),
    'created_at':integer('Unix 秒。',format='int64'),'updated_at':integer('Unix 秒。',format='int64'),
    'resolution':text(),'ratio':text(),'duration':integer('实际时长的整数表示；精确时长应检查媒体。'),
    'frames':integer(),'framespersecond':integer(),'seed':integer(),'generate_audio':boolean(),'draft':boolean(),
    'output_format':text(),'priority':integer(),'service_tier':text(),'execution_expires_after':integer(),'safety_identifier':text(),
    'usage':ref('VideoUsage'),'tools':array(ref('WebSearchTool')),
}, ['id','model','status'], '视频任务快照。字段按模型及状态返回；成功读 content，失败读 error。普通任务记录保留 7 天；当前 Draft 记录规则见官方文档。')
S['TaskCreated'] = obj({'id':text('用此 ID 查询任务。',example='cgt-example')},['id'])
S['VideoTaskList'] = obj({'total':integer(minimum=0),'items':array(ref('VideoTask'))}, ['total','items'])

image_examples = {
    'text_to_image':{'summary':'文生图','value':{'model':'YOUR_SEEDREAM_MODEL_ID','prompt':'一只橘猫坐在窗边，柔和晨光，清晰自然的摄影画面','size':'2048x2048','response_format':'url','stream':False,'watermark':True}},
    'reference_images':{'summary':'参考图编辑','value':{'model':'YOUR_SEEDREAM_MODEL_ID','prompt':'保留参考图的主体，将背景改为温暖的书房','image':['https://example.com/reference.png'],'size':'2048x2048','response_format':'b64_json','watermark':True}},
    'sequence':{'summary':'组图：最多三张，非严格 n','value':{'model':'YOUR_SEEDREAM_MODEL_ID','prompt':'同一只橘猫的三个连续镜头：望向窗外、转头、伸懒腰','size':'2K','sequential_image_generation':'auto','sequential_image_generation_options':{'max_images':3},'stream':True}},
}
video_examples = {
    'text_to_video':{'summary':'文生视频','value':{'model':'YOUR_SEEDANCE_MODEL_ID','content':[{'type':'text','text':'一只橘猫在窗边缓慢转头，晨光，固定机位'}],'duration':5,'ratio':'16:9','resolution':'720p'}},
    'first_last_frame':{'summary':'首尾帧','value':{'model':'YOUR_SEEDANCE_MODEL_ID','content':[{'type':'text','text':'在两帧之间自然地转头微笑'},{'type':'image_url','image_url':{'url':'https://example.com/first.png'},'role':'first_frame'},{'type':'image_url','image_url':{'url':'https://example.com/last.png'},'role':'last_frame'}],'duration':5,'ratio':'adaptive','resolution':'720p','return_last_frame':True}},
    'multimodal_reference':{'summary':'全模态参考','value':{'model':'YOUR_SEEDANCE_MODEL_ID','content':[{'type':'text','text':'采用参考图中的人物外观，参考视频中的动作和镜头，配合参考音频节奏'},{'type':'image_url','image_url':{'url':'https://example.com/person.png'},'role':'reference_image'},{'type':'video_url','video_url':{'url':'https://example.com/action.mp4'},'role':'reference_video'},{'type':'audio_url','audio_url':{'url':'https://example.com/music.mp3'},'role':'reference_audio'}],'duration':5,'ratio':'16:9','resolution':'720p','generate_audio':True}},
}
example_task={'id':'cgt-example','model':'YOUR_SEEDANCE_MODEL_ID','status':'succeeded','content':{'video_url':'https://example.com/generated.mp4','last_frame_url':'https://example.com/last.jpg'},'resolution':'720p','ratio':'16:9','duration':5,'framespersecond':24,'created_at':1794355200,'updated_at':1794355260}
error_responses = {'default': response(ref('ApiError'),'HTTP 错误或供应商错误对象；实际 code 以官方错误码为准。')}
ops = {
 '/images/generations':{'post':{
  'tags':['图片生成'],'operationId':'generateImages','summary':'Seedream · 文生图、参考图编辑、组图',
  'description':'同步 JSON / SSE 两种返回形态。**该图片接口不返回可轮询的视频任务 ID。** 图片模型、数量和尺寸的条件限制按官方文档。示例中的模型 ID、素材链接均为占位值。',
  'externalDocs':external('images'),
  'requestBody':{'required':True,'content':{'application/json':{'schema':ref('ImageGenerationRequest'),'examples':image_examples}}},
  'responses':{'200':{'description':'按 stream 选择 JSON 或 SSE。HTTP 成功时仍需检查单图 error / 顶层 error。','content':{
   'application/json':{'schema':ref('ImageGenerationResponse'),'example':{'model':'YOUR_SEEDREAM_MODEL_ID','created':1794355200,'data':[{'url':'https://example.com/generated.png','size':'2048x2048'}]}},
   'text/event-stream':{'schema':text('每条 SSE data 按 ImageStreamEvent 解析。'),'example':'event: image_generation.partial_succeeded\ndata: {"type":"image_generation.partial_succeeded","image_index":0,"url":"https://example.com/generated.png"}\n\nevent: image_generation.completed\ndata: {"type":"image_generation.completed","usage":{"generated_images":1}}\n\n'}
  }},**error_responses}
 }},
 '/contents/generations/tasks':{
  'post':{'tags':['视频生成'],'operationId':'createVideoTask','summary':'Seedance · 创建视频任务','description':'提交后返回 id；同一个 id 用于后续查询或取消。生成模式由 content 的媒体类型和 role 表达。','externalDocs':external('create'),
   'requestBody':{'required':True,'content':{'application/json':{'schema':ref('VideoGenerationRequest'),'examples':video_examples}}},
   'responses':{'200':response(ref('TaskCreated'),'任务已创建。',{'id':'cgt-example'}),**error_responses},
   'callbacks':{'taskStatusChanged':{'{$request.body#/callback_url}':{'post':{'summary':'方舟向调用者提供的 callback_url 推送任务状态','requestBody':{'required':True,'content':{'application/json':{'schema':ref('VideoTask')}}},'responses':{'200':{'description':'调用者确认已接收。'}},'security':[]}}}}
  },
  'get':{'tags':['任务管理'],'operationId':'listVideoTasks','summary':'分页与筛选视频任务','description':'支持状态、推理接入点、任务 ID 和服务等级筛选。filter.task_ids 采用重复查询参数。','externalDocs':external('list'),
   'parameters':[query('page_num',integer(minimum=1,maximum=500,default=1)),query('page_size',integer(minimum=1,maximum=500,default=20)),query('filter.status',ref('TaskStatus'),'筛选任务状态。'),query('filter.model',text('Endpoint ID 精确匹配。')),query('filter.service_tier',enum(['default','flex'],default='default')),{**query('filter.task_ids',array(text()),'例如 filter.task_ids=id1&filter.task_ids=id2。'),'style':'form','explode':True}],
   'responses':{'200':response(ref('VideoTaskList'),'分页结果。',{'total':1,'items':[example_task]}),**error_responses}
  }
 },
 '/contents/generations/tasks/{id}':{
  'parameters':[{'name':'id','in':'path','required':True,'schema':text(),'description':'创建接口返回的任务 ID。'}],
  'get':{'tags':['任务管理'],'operationId':'getVideoTask','summary':'查询任务状态与产物','description':'成功状态为 succeeded（不是 completed）。读取 content.video_url 后及时下载或转存。官方此处为轮询接口；没有将我们网关的 SSE events 路由冒充为方舟接口。','externalDocs':external('get'),'responses':{'200':response(ref('VideoTask'),'任务快照。',example_task),**error_responses}},
  'delete':{'tags':['任务管理'],'operationId':'deleteOrCancelVideoTask','summary':'取消排队任务 / 删除终态记录','description':'**这不是通用的强制停止接口。**\n\n| 调用前状态 | 操作 |\n|---|---|\n| queued | 取消排队，变为 cancelled |\n| running | 不支持 |\n| succeeded / failed / cancelled / expired | 删除记录，之后无法查询 |\n\n依据 2026-11-11 实际读取的官方页面。不要在路由切换、断开连接或等待超时时自动调用 DELETE。','externalDocs':external('delete'),'responses':{'200':response(obj({}),'操作成功，返回空对象。',{}),**error_responses}}
 }
}

spec = {
 'openapi':'3.0.3',
 'info':{'title':'火山方舟 · Seedream / Seedance API 参考','version':'2026-11-11-reference.1','description':
  '**本地整理版，非火山官方发布的原始 OpenAPI 文件。** 依据官方文档与官方 Python SDK 核对，用于 ComfyUI2API 接口设计讨论。\n\n包含图片生成、视频生成、任务查询、列表、取消或删除，以及可选 webhook 的结构。条件限制以每个接口的官方原文为准；不包含计费、素材库、3D 或其他方舟产品接口。\n\n**模型能力不等同于接口字段集合**：时长、尺寸、参考素材数量、编辑与延长能力随具体模型变化。示例使用占位模型 ID 和素材 URL。\n\n[Toonflow 适配说明](./toonflow-compatibility.html) · [下载 OpenAPI JSON](./openapi.json)\n\n核对日期：2026-11-11（Asia/Shanghai）。'},
 'servers':[{'url':'https://ark.cn-beijing.volces.com/api/v3','description':'火山方舟北京区域官方调用地址'}],
 'security':[{'ArkApiKey':[]}],
 'tags':[{'name':'图片生成','description':'直接返回图像结果，可选 SSE。'},{'name':'视频生成','description':'先创建异步任务。'},{'name':'任务管理','description':'查询、筛选、取消排队或删除记录。'}],
 'paths':ops,
 'components':{'securitySchemes':{'ArkApiKey':{'type':'http','scheme':'bearer','description':'方舟 API Key；本地文档查看不需要密钥。'}},'schemas':S},
 'externalDocs':external('create'),
 'x-provenance':{'kind':'locally-curated-reference-not-official-export','retrieved_on':'2026-11-11','official_documentation':SOURCES,'official_sdk':{'repository':'https://github.com/volcengine/ark-runtime-python','commit':'8dc029e4a15db3f60a5b5edc28433430751c839e'},'toonflow':{'repository':'https://github.com/HBAI-Ltd/Toonflow-app','commit':'6086cdffceb704a632eca143dd16cd461a78cdac'},'scope':'Core image/video/task operations; model-specific and non-media APIs are not exhaustive.'}
}
(ROOT / 'openapi.json').write_text(json.dumps(spec,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print('Wrote openapi.json:', sum(1 for p in ops.values() for m in p if m in ['get','post','delete']), 'HTTP operations;',len(S),'schemas')
