import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const data=JSON.parse(readFileSync(new URL('../public/snapshot.json',import.meta.url),'utf8'));
test('fixture is explicitly synthetic and never silently production',()=>{
  assert.equal(data.schema,'factory-twin/1');
  assert.equal(data.mode,'demo_fixture');
  assert.match(data.source,/SYNTHETIC/);
  assert.ok(data.events.length>0);
  assert.ok(data.events.every(e=>/^[a-f0-9]{16}$/.test(e.ref)));
});
