"""Synthetic, offline audit probes. Does not change application state.

Author: Codex — GPT-6. Run with the bundled Python runtime.
"""
import json
import sys
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'Solwise-V1-main' / 'src'))

from gambit.insights.pricing import _no_change
from gambit.review.ai_review import review
from gambit.review.facts import Facts
from gambit.web import held_uploads

class FakeLedger:
    def reserve(self, *args, **kwargs): return 'synthetic'
    def settle(self, *args, **kwargs): pass
    def fail(self, *args, **kwargs): pass

class FakePricing:
    def cost_micro(self, *args): return 0

class FakeClient:
    usage = {'prompt_tokens': 1, 'completion_tokens': 1}
    def generate_json(self, *args, **kwargs):
        return {'verdict': 'concerns', 'concerns': [
            {'ref': 'F999', 'kind': 'wrong_sign', 'explanation': 'The sign is wrong.'}]}

facts = Facts('synthetic', ({'id': 'F1', 'value': '100', 'category': 'total', 'rows': [1]},),
              {'1': ['Profit', '100']}, (), {}, 'all 1 lines', frozenset({'F1', 'r1'}))
outcome = review(facts, owner_id='synthetic', client=FakeClient(), ledger=FakeLedger(),
                 pricing=FakePricing(), limits=None)
print(json.dumps({'probe': 'rejected_ai_concern', 'state': outcome.state,
                  'retained_concerns': len(outcome.concerns)}))
assert outcome.state == 'done' and len(outcome.concerns) == 0

months = [SimpleNamespace(changed=False, price=Decimal('100') * Decimal('1.04') ** i)
          for i in range(6)]
history = SimpleNamespace(item='Synthetic item', months=months)
ideas = _no_change([history], {'Synthetic item': [SimpleNamespace(source_row=2)]})
print(json.dumps({'probe': 'cumulative_price_change', 'actual_increase_percent':
                  str((months[-1].price / months[0].price - 1) * 100),
                  'displayed_claim': ideas[0].text}))
assert 'has not changed' in ideas[0].text

clock = [0.0]
store = held_uploads.HeldUploads(clock=lambda: clock[0], hold_seconds=1)
record = store.hold(owner_id='synthetic', business_id=None, business_label='', filename='sample.csv', data=b'12345')
clock[0] = 2.0
print(json.dumps({'probe': 'idle_expiry', 'expired_record_still_in_memory': record.upload_id in store._records,
                  'accessible_after_get': store.get('synthetic', record.upload_id) is not None}))
assert record.upload_id not in store._records

original_cap = held_uploads.MAX_HELD_BYTES
held_uploads.MAX_HELD_BYTES = 10
try:
    store = held_uploads.HeldUploads()
    record = store.hold(owner_id='synthetic', business_id=None, business_label='', filename='sample.xlsx', data=b'12345')
    updated = store.update_fields('synthetic', record.upload_id, workbook=b'0123456789')
    total = len(updated.data) + len(updated.workbook)
    print(json.dumps({'probe': 'workbook_memory_cap', 'configured_cap': 10, 'retained_bytes': total}))
    assert total > 10
finally:
    held_uploads.MAX_HELD_BYTES = original_cap
