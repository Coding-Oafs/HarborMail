"use strict";
const Organize=(()=>{
 const key=role=>String(role||"").trim().replace(/\s+/g," ").toLowerCase();
 function dateString(d){return [d.getFullYear(),String(d.getMonth()+1).padStart(2,"0"),String(d.getDate()).padStart(2,"0")].join("-")}
 function plus(days,base=new Date()){const d=new Date(base);d.setDate(d.getDate()+days);return dateString(d)}
 function groups(state){
   const byId=new Map(state.messages.map(m=>[m.id,m])),result=new Map();
   for(const [id,j] of Object.entries(state.jobs||{})){
     if(j.stage==="Ignore")continue;
     const k=j.role?"role:"+key(j.role):"id:"+id;
     const m=byId.get(id)||{...j.summary,missing:true};
     if(!result.has(k))result.set(k,{key:k,title:j.role||m.subject,stage:j.stage,due:j.due,items:[]});
     result.get(k).items.push({m,j});
   }
   for(const g of result.values()){
     g.items.sort((a,b)=>Date.parse(b.m.date)-Date.parse(a.m.date));
     const latest=g.items[0].j;
     g.stage=latest.stage;g.due=latest.due;
     g.search=key([g.title,...g.items.flatMap(({m,j})=>[m.sender,m.sender_email,m.subject,m.to,j.notes])].join(" "));
   }
   return [...result.values()].sort((a,b)=>Number(a.stage==="Closed")-Number(b.stage==="Closed")||(a.due||"9999").localeCompare(b.due||"9999")||Date.parse(b.items[0].m.date)-Date.parse(a.items[0].m.date));
 }
 function matches(g,filter,q){
   if(!g.search.includes(key(q)))return false;
   if(!filter||filter===g.stage)return true;
   if(g.stage==="Closed")return false;
   if(filter==="Due")return !!g.due&&g.due<=plus(0);
   if(filter==="Unscheduled")return !g.due;
   return filter==="Next 7 days"&&g.due>=plus(0)&&g.due<plus(7);
 }
 function related(m,messages){
   const subject=x=>key(x.subject).replace(/^(?:(?:re|fw|fwd)\s*:\s*)+/i,"");
   const s=subject(m);
   if(!s||s==="(no subject)")return [];
   const contacts=x=>new Set((String(x.folder==="sent"?x.to:x.sender_email).toLowerCase().match(/[^\s<>,;"]+@[^\s<>,;"]+/g)||[]));
   const peers=contacts(m);
   return messages.filter(x=>x.id!==m.id&&x.account_id===m.account_id&&x.folder!=="trash"&&subject(x)===s&&[...contacts(x)].some(a=>peers.has(a))).sort((a,b)=>Date.parse(b.date)-Date.parse(a.date));
 }
 function refine(m,f){
   return (!f.from||key(m.sender+" "+m.sender_email).includes(key(f.from)))&&(!f.files||m.has_attachments)&&(!f.star||m.starred)&&(!f.since||(Number.isFinite(Date.parse(m.date))&&dateString(new Date(m.date))>=f.since));
 }
 return {groups,matches,related,refine,key,plus};
})();
if(typeof module!=="undefined")module.exports=Organize;
