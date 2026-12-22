"""Count successful Skill calls only; never print raw events or tool data."""
import json
import sys

names = ('frontend-design', 'product-verification', 'karpathy-guidelines')
calls, successes = {}, set()
with open(sys.argv[1], encoding='utf-8', errors='replace') as stream:
    for line in stream:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        for part in (event.get('message') or {}).get('content') or []:
            if not isinstance(part, dict):
                continue
            if part.get('type') == 'tool_use' and part.get('name') == 'Skill':
                name = (part.get('input') or {}).get('skill')
                if name in names and part.get('id'):
                    calls[part['id']] = name
            if part.get('type') == 'tool_result' and not part.get('is_error'):
                successes.add(part.get('tool_use_id'))
print('skill-counts', *(f'{name}={sum(calls.get(k) == name for k in successes)}' for name in names))
