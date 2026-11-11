import json, sys
from pathlib import Path
root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root/'artifacts/api-design/tooling'))
sys.path.insert(0,str(root/'src'))
from openapi_spec_validator import validate
from jsonschema import Draft202012Validator
from comfyui2api_contract.api import app
spec=app.openapi()
validate(spec)

count=0
for path,item in spec['paths'].items():
    for method,operation in item.items():
        sections=list(operation.get('requestBody',{}).get('content',{}).values())
        for response in operation.get('responses',{}).values():
            sections.extend(response.get('content',{}).values())
        for section in sections:
            cases=[v['value'] for v in section.get('examples',{}).values() if 'value' in v]
            if 'example' in section: cases.append(section['example'])
            for case in cases:
                Draft202012Validator({**section['schema'], 'components': spec['components']}).validate(case)
                count+=1
result={'openapi_valid':True,'openapi_version':spec['openapi'],'operations':sum(len(item) for item in spec['paths'].values()),'examples_validated':count,'implementation':'design preview only; no generation or cancellation executed'}
(root/'artifacts/api-design/validation.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
print(json.dumps(result,ensure_ascii=False))
