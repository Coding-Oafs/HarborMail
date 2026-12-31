// Exercise the board, linked edit and draft flow with a small in-memory DOM.
const fs=require("node:fs"),vm=require("node:vm"),path=require("node:path"),assert=require("node:assert/strict");
const source=name=>fs.readFileSync(path.join(__dirname,"../static",name),"utf8");
class Element {
 constructor(tag){this.tag=tag;this.dataset={};this.children=[];this.value="";this.open=false;this.isConnected=true;this.classList={toggle(){},remove(){},add(){}}}
 insertBefore(item,ref){this.children.splice(this.children.indexOf(ref),0,item)} prepend(item){this.children.unshift(item)} append(...items){this.children.push(...items)}
 replaceChildren(...items){this.children=items}
 add(item){this.append(item)}
 addEventListener(name,fn){this[name]=fn}
 setAttribute(k,v){this[k]=v}
 querySelectorAll(){return []}
 querySelector(){return new Element("span")}
 showModal(){this.open=true}
 close(){this.open=false}
 reset(){}
 focus(){}
 get lastChild(){return this.children.at(-1)||new Element("span")}
 get lastElementChild(){return this.lastChild}
 get options(){return this.children}
}
const elements=new Map([...source("index.html").matchAll(/\bid="([^"]+)"/g)].map(m=>[m[1],new Element(m[1])]));
const document={getElementById:id=>elements.get(id),createElement:tag=>new Element(tag),createElementNS:(_,tag)=>new Element(tag),createDocumentFragment:()=>new Element("fragment"),body:new Element("body"),documentElement:new Element("html"),addEventListener(){},querySelectorAll:()=>[],querySelector:()=>null};
const storage={getItem:()=>null,setItem(){}};
const m={id:"a",subject:"Interview",account_id:"1",sender:"Riley",sender_email:"r@example.org",date:"2026-01-01",folder:"inbox",read:true};
const fixture={accounts:[{provider:"gmail",id:"1",email:"example@example.org"}],messages:[m],demo:false,jobs:{a:{role:"Maps / Analyst",stage:"Interview",due:"2001-01-01",summary:m,notes:"Map demo"}}};
const requests=[];
const ctx=vm.createContext({document,window:{},Option:Element,console,location:{hash:"#token=fixture",protocol:"http:"},history:{replaceState(){}},sessionStorage:storage,localStorage:storage,URLSearchParams,AbortSignal,matchMedia:()=>({addEventListener(){}}),setInterval(){},clearTimeout(){},setTimeout(){},fetch:async url=>{requests.push(url);return {ok:true,json:async()=>url==="/api/state"?fixture:{reply_to:"contact@example.org"}}}});
ctx.window=ctx;
for(const file of ["smart.js","jobs.js","organize.js","app.js"])vm.runInContext(source(file),ctx);
(async()=>{
 await vm.runInContext("refreshState()",ctx);
 elements.get("quickJobs").onclick();
 assert(elements.get("board").open);
 const card=elements.get("boardCards").children[0].children[0];
 assert.equal(card.children[1].textContent,"Maps / Analyst");
 const controls=card.children.at(-1);
 controls.children[0].click();
 assert.equal(elements.get("jobNotes").value,"Map demo");
 elements.get("jobEditor").close();
 const draft=controls.children.at(-1);
 await draft.click({currentTarget:draft});
 assert(elements.get("composeDialog").open);
 assert.equal(elements.get("composeTo").value,"contact@example.org");
 assert.match(elements.get("composeBody").value,/Maps \/ Analyst/);
 assert(!requests.includes("/api/send"));
 console.log("Board rendering, editing and draft review passed.");
})().catch(e=>{console.error(e);process.exitCode=1});
