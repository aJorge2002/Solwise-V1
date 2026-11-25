"""Local browser fixture: fake auth/model, all stores in a temporary directory. Never the live server."""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path('C:/Users/ajorg/Solwise V2')
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'tests')]
TEMP = Path(tempfile.mkdtemp(prefix='solwise-continuation-browser-'))
for suffix in ('DB', 'BOOKS_DB', 'SALES_DB', 'AI_DB', 'CHAT_DB', 'SESSIONS_DB', 'BALANCE_DB', 'DOCUMENTS_DB', 'SOURCES_DB'):
    os.environ['GAMBIT_' + suffix + '_PATH'] = str(TEMP / (suffix.lower() + '.db'))
os.environ.pop('GAMBIT_AUTH_ENABLED', None)

from accuracy_cases import CASES
from test_accuracy_benchmark import run_case, OWNER
from test_financial_upload_web import FinEnv
from chat_support import reply
from gambit.research.groq import ChatReply, ToolCall


class FakeModel:
    usage = {'prompt_tokens': 1500, 'completion_tokens': 100}
    calls = 0

    def generate_json(self, instruction, prompt, **kwargs):
        self.calls += 1
        payload = json.loads(prompt)
        def ref(subject=None, label=None):
            return next(m['r'] for m in payload['metrics'] if m['p'] == '2025' and
                        (not subject or m.get('s', '').startswith(subject)) and (not label or m['l'] == label))
        data = reply()
        share = 'share' in payload['question'].lower() or 'percent' in payload['question'].lower()
        data['calculations'] = [{'op': 'share' if share else 'sum', 'operands': [ref(subject='Payroll'),
                                 ref(label='Net revenue') if share else ref(subject='Rent')]}]
        return json.dumps(data)

    def chat(self, messages, **kwargs):
        self.calls += 1
        payload = json.loads(messages[1]['content'])
        tools = [m for m in messages if m['role'] == 'tool']
        if tools:
            result = json.loads(tools[-1]['content'])
            return ChatReply(result.get('text') or result.get('error') or 'I need a named figure.', (), 'stop')
        if 'failure' in payload['question'].lower():
            return ChatReply('Your net revenue is $999,999.00.', (), 'stop')
        if 'payroll' in payload['question'].lower():
            rows = payload.get('figures', [])
            def handle(name):
                return next(r['id'] for r in rows if name in r['what'] and '(2025)' in r['what'])
            share = 'share' in payload['question'].lower() or 'percent' in payload['question'].lower()
            values = [handle('Payroll'), handle('Net revenue') if share else handle('Rent')]
            return ChatReply('', (ToolCall('calculate-1', 'calculate', json.dumps({'op': 'share' if share else 'sum', 'figures': values})),), 'tool_calls')
        return ChatReply('I can explain a named figure or calculate a sum or a share. What would you like to check?', (), 'stop')


model = FakeModel()
env = FinEnv(TEMP, model=model)
for width in (1280, 375):
    client = env.signed_in(f'owner{width}@accuracy.test')
    result = run_case(env, client, next(c for c in CASES if c.id == 'PL-N1'))

# No outside network is possible through the application/provider paths.
import socket
socket.create_connection = lambda *a, **k: (_ for _ in ()).throw(AssertionError('External network blocked in browser fixture'))

print(json.dumps({'url': 'http://127.0.0.1:5097', 'report': result['location'], 'temporary_stores': str(TEMP)}), flush=True)
env.app.run(host='127.0.0.1', port=5097, debug=False, use_reloader=False)
