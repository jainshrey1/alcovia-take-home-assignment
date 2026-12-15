// Optional render smoke test. Run through run_ui_smoke.py with Node 18+.
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const base = process.argv[2];
const appNode = {innerHTML:''};
const toastNode = {textContent:'',className:''};
const document = {
  getElementById: id => id === 'app' ? appNode : toastNode,
  querySelector: () => null,
  addEventListener: () => {},
};
const context = vm.createContext({
  document, location:{search:'',href:base}, URLSearchParams, Intl, Date, console,
  fetch:(path, options)=>fetch(new URL(path,base),options),
  setInterval:()=>0, setTimeout:()=>0, clearTimeout:()=>{},
});
async function main() {
  for (const file of ['operations.js','app.js']) vm.runInContext(fs.readFileSync(file,'utf8'),context,{filename:file});
  for(let i=0;i<100&&!appNode.innerHTML.includes('Student onboarding');i++) await new Promise(r=>setTimeout(r,50));
  assert.match(appNode.innerHTML,/Student onboarding/);
  for(const [tab,expected] of [['pipeline','Student pipeline'],['activity','Notification outbox'],['settings','Adaptive question tree'],['engagement','Student learning and monitoring']]){
    vm.runInContext(`activeTab='${tab}';render();`,context);
    assert.ok(appNode.innerHTML.includes(expected),`Missing ${expected}`);
  }
  const state=await (await fetch(base+'/api/state')).json();
  const active=state.students.find(s=>s.stage==='active');
  const updated=await (await fetch(base+`/api/students/${active.id}/learning`,{
    method:'POST',headers:{'content-type':'application/json'},body:'{}'
  })).json();
  const token=updated.students.find(s=>s.id===active.id).learningLink.split('=')[1];
  await vm.runInContext(`learningPortal('${token}')`,context);
  assert.match(appNode.innerHTML,/Are you preparing for a competitive exam/);
  console.log('UI render smoke checks passed');
}
main().catch(error=>{console.error(error);process.exitCode=1;});
