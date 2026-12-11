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

const previewStart=html.indexOf('  // BEGIN foreground position preview.');
const previewEnd=html.indexOf('  // END foreground position preview.',previewStart);
assert.ok(previewStart>=0 && previewEnd>previewStart);
function previewFixture(){
  const elements=new Map(), watches=[], cleared=[], layers=[], removed=[];
  function element(id){
    if(!elements.has(id))elements.set(id,{disabled:false,textContent:'',events:{},addEventListener(event,fn){this.events[event]=fn;}});
    return elements.get(id);
  }
  function layer(point,options){
    const item={point,options,addTo(){layers.push(this);return this;},setLatLng(p){this.point=p;},setRadius(n){this.options.radius=n;}};
    return item;
  }
  const state={
    $:element,positionWatch:null,positionEpoch:0,positionActive:false,positionMarker:null,positionAccuracy:null,
    canUseMaps:()=>true,updateRouteButton:()=>{},signOut:element('signOut'),
    document:element('document'),window:element('window'),
    navigator:{geolocation:{watchPosition(ok,fail,options){watches.push({ok,fail,options});return watches.length-1;},clearWatch(id){cleared.push(id);}}},
    scoutMap:{setView(){},getZoom(){return 11;},removeLayer(l){removed.push(l);}},
    L:{circle:layer,circleMarker:layer}
  };
  state.document.hidden=false;state.window.isSecureContext=true;
  vm.createContext(state);vm.runInContext(html.slice(previewStart,previewEnd),state);
  return {state,element,watches,cleared,layers,removed,start:()=>element('hsPositionStart').onclick(),stop:()=>element('hsPositionStop').onclick()};
}
function liveFix(accuracy=10,latitude=45,timestamp=Date.now()){return {coords:{latitude,longitude:-94,accuracy},timestamp};}
test('live position starts only on request, updates markers, stops and discards stale callbacks',()=>{
  const f=previewFixture();assert.equal(f.watches.length,0);f.start();assert.equal(f.watches.length,1);
  f.watches[0].ok(liveFix());assert.equal(f.layers.length,2);
  f.watches[0].ok(liveFix(20,46));assert.equal(f.layers.length,2);assert.equal(f.layers[1].point[0],46);
  f.stop();assert.deepEqual(f.cleared,[0]);assert.equal(f.removed.length,2);assert.equal(f.state.positionActive,false);
  f.watches[0].ok(liveFix());assert.equal(f.layers.length,2);
});
test('inaccurate or stale positions clear the last marker',()=>{
  const f=previewFixture();f.start();f.watches[0].ok(liveFix());f.watches[0].ok(liveFix(150));
  assert.equal(f.removed.length,2);assert.equal(f.state.positionMarker,null);
  f.watches[0].ok(liveFix(10,45,Date.now()-16000));assert.equal(f.layers.length,2);
  f.watches[0].ok(liveFix());assert.equal(f.layers.length,4);
});
test('hide, exit, sign-out, and denied permission stop watch and clear markers',()=>{
  for(const [id,event] of [['document','visibilitychange'],['window','pagehide'],['signOut','click']]){
    const f=previewFixture();f.start();f.watches[0].ok(liveFix());f.state.document.hidden=true;
    f.element(id).events[event]();assert.deepEqual(f.cleared,[0]);assert.equal(f.state.positionActive,false);assert.equal(f.state.positionMarker,null);
  }
  const f=previewFixture();f.start();f.watches[0].fail();assert.deepEqual(f.cleared,[0]);
});
