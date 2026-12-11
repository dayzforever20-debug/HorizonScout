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
  const elements=new Map(), watches=[], cleared=[], layers=[], removed=[], timers=new Map();
  let timerId=0;
  function element(id){
    if(!elements.has(id))elements.set(id,{disabled:false,textContent:'',events:{},addEventListener(event,fn){this.events[event]=fn;}});
    return elements.get(id);
  }
  function layer(point,options){
    const item={point,options,addTo(){layers.push(this);return this;},setLatLng(p){this.point=p;},setRadius(n){this.options.radius=n;}};
    return item;
  }
  const state={
    $:element,activeGeometry:null,positionComparisonAllowed:false,positionWatch:null,positionExpiry:null,positionEpoch:0,positionActive:false,positionMarker:null,positionAccuracy:null,
    canUseMaps:()=>true,updateRouteButton:()=>{},signOut:element('signOut'),
    document:element('document'),window:element('window'),
    navigator:{geolocation:{watchPosition(ok,fail,options){watches.push({ok,fail,options});return watches.length-1;},clearWatch(id){cleared.push(id);}}},
    scoutMap:{setView(){},getZoom(){return 11;},removeLayer(l){removed.push(l);}},
    L:{circle:layer,circleMarker:layer},
    setTimeout(fn,delay){const id=++timerId;timers.set(id,{fn,delay});return id;},
    clearTimeout(id){timers.delete(id);}
  };
  state.document.hidden=false;state.window.isSecureContext=true;
  vm.createContext(state);vm.runInContext(html.slice(previewStart,previewEnd),state);
  return {state,element,watches,cleared,layers,removed,timers,start:()=>element('hsPositionStart').onclick(),stop:()=>element('hsPositionStop').onclick()};
}
let fixtureTimestamp=0;
function liveFix(accuracy=10,latitude=45,timestamp){
  if(timestamp===undefined){fixtureTimestamp=Math.max(Date.now(),fixtureTimestamp+1);timestamp=fixtureTimestamp;}
  return {coords:{latitude,longitude:-94,accuracy},timestamp};
}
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
  const f=previewFixture();f.start();f.watches[0].fail({code:1});assert.deepEqual(f.cleared,[0]);
});

test('distance is measured to route segments, not only vertices, including the date line',()=>{
  const f=previewFixture();
  const distance=(geometry,lat,lng)=>f.state.positionRouteDistance(f.state.preparePositionRoute(geometry),lat,lng);
  assert.ok(distance({type:'LineString',coordinates:[[-95,0],[-93,0]]},0,-94)<0.01);
  const away=distance({type:'LineString',coordinates:[[-95,0],[-93,0]]},0.01,-94);
  assert.ok(away>1100 && away<1120);
  assert.ok(distance({type:'LineString',coordinates:[[179,0],[-179,0]]},0,180)<0.01);
  const gap={type:'MultiLineString',coordinates:[[[-95,0],[-94.5,0]],[[-93.5,0],[-93,0]]]};
  assert.ok(distance(gap,0,-94)>55000);
  for(const geometry of [null,{type:'LineString',coordinates:[[0,0],[181,0]]},{type:'LineString',coordinates:[[0,0],[180,0]]},{type:'LineString',coordinates:[[0,0],[0,0]]}]){
    assert.equal(f.state.preparePositionRoute(geometry),null);
  }
});
test('deviation requires independent fixes over time; uncertain fixes reset evidence',()=>{
  const f=previewFixture(), s={first:null,last:null,count:0}, classify=f.state.positionDeviation;
  assert.equal(classify(s,500,15,1000),'checking');
  assert.equal(classify(s,500,15,1000),'repeat');
  assert.equal(classify(s,500,15,5000),'checking');
  assert.equal(classify(s,500,15,11000),'away');
  assert.equal(classify(s,130,80,12000),'near');
  assert.equal(classify(s,500,15,13000),'checking');
  assert.equal(classify(s,500,150,20000),'unknown');
  assert.equal(classify(s,500,15,24000),'checking');
  assert.equal(classify(s,500,15,40000),'checking');
});
test('route warning requires eligible route and disappears when stopped or GPS is uncertain',()=>{
  const f=previewFixture(), route={type:'LineString',coordinates:[[-94,45],[-94,46]]};
  f.state.activeGeometry=route;f.state.positionComparisonAllowed=true;
  f.start();
  const now=Date.now();
  for(const offset of [-11000,-6000,0])f.watches[0].ok(liveFix(10,44.99,now+offset));
  assert.match(f.element('hsRoutePositionStatus').textContent,/Possible off-route/);
  f.watches[0].ok(liveFix(150));
  assert.equal(f.element('hsRoutePositionStatus').hidden,true);
  f.watches[0].ok(liveFix(10));
  assert.match(f.element('hsRoutePositionStatus').textContent,/NOT verified/);
  f.stop();assert.equal(f.element('hsRoutePositionStatus').hidden,true);
  f.state.positionComparisonAllowed=false;f.start();f.watches[1].ok(liveFix());
  assert.match(f.element('hsRoutePositionStatus').textContent,/comparison unavailable/);
});

test('mapped remaining distance is withheld for overlapping routes or disconnected geometry',()=>{
  const f=previewFixture();
  const prepare=f.state.preparePositionRoute, match=f.state.positionRouteMatch;
  const route=prepare({type:'LineString',coordinates:[[-94,45],[-94,46]]});
  const middle=match(route,45.5,-94,10);
  assert.ok(middle.distance<0.01);
  assert.ok(middle.remaining>55500 && middle.remaining<55700);
  const loop=prepare({type:'LineString',coordinates:[[-94,45],[-94,46],[-94,45]]});
  assert.equal(match(loop,45.5,-94,10).remaining,null);
  const multi=prepare({type:'MultiLineString',coordinates:[[[-94,45],[-94,45.5]],[[-94,45.5],[-94,46]]]});
  assert.equal(match(multi,45.4,-94,10).remaining,null);
  assert.equal(match(route,44.99,-94,10).remaining,null);
});
test('position expires without a fresh callback and old callbacks cannot revive it',()=>{
  const f=previewFixture();f.start();const now=Date.now();
  f.watches[0].ok(liveFix(10,45,now));
  assert.equal(f.timers.size,1);assert.equal(f.layers.length,2);
  const timer=[...f.timers.values()][0];assert.ok(timer.delay<=15000);
  f.timers.clear();timer.fn();
  assert.equal(f.state.positionMarker,null);
  assert.match(f.element('hsPositionStatus').textContent,/GPS signal is stale/);
  f.watches[0].ok(liveFix(10,45,now));assert.equal(f.layers.length,2);
  f.watches[0].ok(liveFix(10,45,now+1));assert.equal(f.layers.length,4);
  f.stop();assert.equal(f.timers.size,0);
  timer.fn();assert.equal(f.state.positionActive,false);
});

test('temporary GPS errors clear the position but allow recovery',()=>{
  const f=previewFixture();f.start();f.watches[0].ok(liveFix());
  f.watches[0].fail({code:3});
  assert.equal(f.state.positionActive,true);
  assert.equal(f.state.positionMarker,null);
  assert.equal(f.timers.size,0);
  assert.equal(f.element('hsRoutePositionStatus').hidden,true);
  assert.match(f.element('hsPositionStatus').textContent,/GPS signal lost/);
  f.watches[0].ok(liveFix());assert.equal(f.layers.length,4);
  f.stop();
});
test('canceled start position explains how to retry',()=>{
  const f=fixture();f.click();f.state.version++;f.callbacks[0].ok(position());
  assert.equal(f.selected.length,0);
  assert.match(f.element('originStatus').textContent,/Trip or account changed/);
});
test('vehicle changes clear dimensions without altering same-mode values',()=>{
  const start=html.indexOf('  let previousVehicleMode = mode.value;');
  const end=html.indexOf("  compareRoutes.addEventListener",start);
  assert.ok(start>=0 && end>start);
  let changeMode;
  const mode={value:'trailer',addEventListener(event,fn){changeMode=fn;}};
  const rigInputs={height:{value:'13'},weight:{value:'18000'}};
  vm.runInNewContext(html.slice(start,end),{mode,rigInputs,updateMode(){}});
  changeMode();assert.equal(rigInputs.height.value,'13');
  mode.value='box_truck';changeMode();
  assert.equal(rigInputs.height.value,'');assert.equal(rigInputs.weight.value,'');
  rigInputs.height.value='10';mode.value='cargo_van';changeMode();
  assert.equal(rigInputs.height.value,'');
});
