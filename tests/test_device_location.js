// Test the actual planner handler with synthetic browser position callbacks.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const test = require('node:test');
const html = fs.readFileSync('index.html','utf8');
const start = html.indexOf('  // One user-initiated fix only.');
const end = html.indexOf('  swapLocations.onclick',start);
assert.ok(start >= 0 && end > start);
const source = html.slice(start,end);

function fixture() {
  const elements = new Map(), callbacks = [], selected = [];
  function element(id) {
    if (!elements.has(id)) elements.set(id,{disabled:false,textContent:'',events:{},addEventListener(event,fn){this.events[event]=fn;}});
    return elements.get(id);
  }
  const state = {
    $:element, gpsRevision:0, gpsPending:false, version:0, accountRevision:0,
    canUseMaps:()=>true, updateRouteButton:()=>{}, signOut:element('signOut'),
    window:element('window'), clearRoute:()=>{},
    selectLocation:(...args)=>selected.push(args),
    navigator:{geolocation:{getCurrentPosition(ok,fail,options){callbacks.push({ok,fail,options});}}}
  };
  vm.createContext(state);
  vm.runInContext(source,state);
  return {state,element,callbacks,selected,click:()=>element('originGps').onclick()};
}
const position = (accuracy=10)=>({coords:{latitude:45,longitude:-94,accuracy}});

test('no location request until explicit click; one accurate fix selects start',()=>{
  const f=fixture();
  assert.equal(f.callbacks.length,0);
  f.click();
  assert.equal(f.callbacks.length,1);
  assert.equal(f.callbacks[0].options.maximumAge,0);
  f.callbacks[0].ok(position());
  assert.equal(f.selected.length,1);
  assert.equal(f.selected[0][0],'origin');
  assert.equal(JSON.stringify(f.selected[0][1]),'[45,-94]');
  assert.equal(f.state.gpsPending,false);
});
test('inaccurate or denied location does not select coordinates',()=>{
  const f=fixture();f.click();f.callbacks[0].ok(position(150));
  assert.equal(f.selected.length,0);
  assert.match(f.element('originStatus').textContent,/not accurate/);
  f.click();f.callbacks[1].fail();
  assert.equal(f.selected.length,0);
  assert.match(f.element('originStatus').textContent,/permission declined/);
});
test('manual edits, sign-out and page exit invalidate stale callbacks',()=>{
  for(const [id,event] of [['originSearch','input'],['signOut','click'],['window','pagehide']]){
    const f=fixture();f.click();f.element(id).events[event]();f.callbacks[0].ok(position());
    assert.equal(f.selected.length,0);assert.equal(f.state.gpsPending,false);
  }
});
test('a changed route or account rejects pending position',()=>{
  for(const key of ['version','accountRevision']){
    const f=fixture();f.click();f.state[key]++;f.callbacks[0].ok(position());
    assert.equal(f.selected.length,0);
  }
});
