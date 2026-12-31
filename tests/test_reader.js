const assert=require("node:assert/strict");
const fs=require("node:fs");
const vm=require("node:vm");
const source=fs.readFileSync(require("node:path").join(__dirname,"../static/app.js"),"utf8");
function section(start,end){return source.slice(source.indexOf(start),source.indexOf(end,source.indexOf(start)))}
const messages=[{id:"gmail-a",account_id:"gmail",subject:"A",snippet:"Preview A",read:true},{id:"outlook-b",account_id:"outlook",subject:"B",snippet:"Preview B",read:true}];
const calls=[];
const context=vm.createContext({
  console,AbortController,setTimeout,clearTimeout,Map,Date,
  document:{querySelector(){return null},body:{classList:{add(){},remove(){}}}},
  getMessage:id=>messages.find(m=>m.id===id),renderMessages(){},renderReader(){},doAction(){},
  api:(path,{signal})=>new Promise((resolve,reject)=>{
    const call={path,signal,resolve,reject};calls.push(call);
    signal.addEventListener("abort",()=>reject(new Error("aborted")),{once:true});
  })
});
vm.runInContext('let selectedId="",detail=null,loadingDetail=false,readSequence=0,readController=null,readSlow=false; const recentDetails=new Map();'+section("function rememberDetail(","async function doAction("),context);
const run=code=>vm.runInContext(code,context);
(async()=>{
  const first=run('openMessage("gmail-a")');
  assert.equal(calls.length,1);
  const second=run('openMessage("outlook-b")');
  assert(calls[0].signal.aborted);
  calls[1].resolve({body:"Outlook body"});
  await Promise.all([first,second]);
  assert.equal(run('detail.id'),"outlook-b");
  assert.equal(run('detail.body'),"Outlook body");
  run('closeReader()');
  const failed=run('openMessage("gmail-a")');
  calls[2].reject(new Error("provider unavailable"));
  await failed;
  assert.match(run('detail.load_error'),/provider unavailable/);
  const retry=run('openMessage("gmail-a")');
  calls[3].resolve({body:"Gmail body"});
  await retry;
  assert.equal(run('detail.body'),"Gmail body");
  assert.equal(run('detail.load_error'),"");
  run('closeReader()');
  await run('openMessage("gmail-a")');
  assert.equal(calls.length,4);
  assert.equal(run('detail.body'),"Gmail body");

  // Exercise the actual viewer construction without needing a graphical browser.
  function node(){return {child:null,hidden:false,textContent:"",classList:{toggle(){}},setAttribute(key,val){this[key]=val},replaceChildren(){this.child=null},append(n){this.child=n}}}
  const nodes=new Map();
  const render=vm.createContext({$:id=>{if(!nodes.has(id))nodes.set(id,node());return nodes.get(id)},document:{createElement:node}});
  vm.runInContext('let loadingDetail=false;let readerView={record:null,plain:false,remote:false,rendered:null};'+section("function renderMessageBody(","function renderReader("),render);
  vm.runInContext('const record={html:\'<p>Example</p><img data-harbor-remote-src="https://example.test/image.png">\',body:"Plain",remote_image_count:1};const message={id:"sample"};renderMessageBody(message,record);',render);
  const blocked=nodes.get("readerBody").child;
  assert.match(blocked.srcdoc,/img-src data:;/);
  assert(!blocked.srcdoc.includes(' src="https://example.test'));
  assert(!blocked.sandbox.includes("allow-scripts"));
  assert(!blocked.sandbox.includes("allow-same-origin"));
  vm.runInContext('readerView.remote=true;renderMessageBody(message,record);',render);
  assert.match(nodes.get("readerBody").child.srcdoc,/img-src data: https:/);
  assert(nodes.get("readerBody").child.srcdoc.includes(' src="https://example.test/image.png"'));
  vm.runInContext('readerView.plain=true;renderMessageBody(message,record);',render);
  assert.equal(nodes.get("readerBody").textContent,"Plain");
  assert.equal(nodes.get("readerBody").child,null);
  console.log("Unified reader cancellation, retry, short-lived cache, and isolated HTML checks passed.");
})().catch(err=>{console.error(err);process.exitCode=1});
