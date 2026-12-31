"use strict";
const $ = id => document.getElementById(id);
const providerTitles = {gmail:"Gmail", icloud:"iCloud", outlook:"Outlook", proton:"Proton"};
const providerLetters = {gmail:"G", icloud:"i", outlook:"O", proton:"P"};
const smart = window.HarborSmart;
const folderTitles = {jobs:"Job search",inbox:"Unified inbox", unread:"Unread", starred:"Starred", sent:"Sent", archive:"Archive", trash:"Trash", ...smart.labels};
const state = {jobs:{},accounts:[],messages:[],demo:false,last_sync:null};
let selectedAccount="",folder="inbox",filter="all",query="",order="newest";
let selectedId="",detail=null,loadingDetail=false,readSequence=0;
let readController=null,readSlow=false;
const recentDetails=new Map();
let readerView={record:null,plain:false,remote:false,rendered:null};
try{const saved=localStorage.getItem("harbor-sort");if(["newest","priority","oldest"].includes(saved))order=saved}catch(_){}
let refreshPromise=null,toastTimer=null,replyId="",composeFiles=[];
let currentProvider="gmail",pendingAuth=null,authTimer=null,connected=false,reconnectId="";
let token="";
try {
  const fragment = new URLSearchParams(location.hash.slice(1));
  token=fragment.get("token")||sessionStorage.getItem("harbor-mail-token")||"";
  if(fragment.has("token")){
    sessionStorage.setItem("harbor-mail-token",token);
    history.replaceState(null,"",location.pathname+location.search);
  }
} catch (_) { token=new URLSearchParams(location.hash.slice(1)).get("token")||""; }
function el(tag,cls,value){const n=document.createElement(tag);n.className=cls||"";if(value!==undefined)n.textContent=value;return n}
function icon(name){
  const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
  const use=document.createElementNS("http://www.w3.org/2000/svg","use");
  use.setAttribute("href","#i-"+name);svg.append(use);svg.setAttribute("aria-hidden","true");return svg;
}
function button(cls,title,iconName,callback,label=""){
  const b=el("button",cls);b.type="button";b.title=title;b.setAttribute("aria-label",title);
  if(iconName)b.append(icon(iconName));if(label)b.append(el("span","",label));b.addEventListener("click",callback);return b;
}
function partFor(v){return Object.prototype.hasOwnProperty.call(providerTitles,v)?v:"other"}
function providerBadge(provider){const key=partFor(provider);return el("span","provider-letter "+key,providerLetters[key]||"?")}
function providerDot(provider){return el("span","provider-dot "+partFor(provider))}
function accountName(a){return a?.label||providerTitles[a?.provider]||a?.email||"Mail account"}
function getAccount(id){return state.accounts.find(a=>a.id===id)}
function getMessage(id){return state.messages.find(m=>m.id===id)}
function address(v){
  if(Array.isArray(v))return v.map(address).filter(Boolean).join(", ");
  if(v&&typeof v==="object")return v.email||v.address||v.name||address(v.emailAddress);
  return String(v||"");
}
function fmtDate(value,full=false){
  if(!value)return "";const date=new Date(value);if(Number.isNaN(date.getTime()))return String(value);
  if(full)return date.toLocaleString([],{dateStyle:"medium",timeStyle:"short"});
  const now=new Date();
  if(date.toDateString()===now.toDateString())return date.toLocaleTimeString([],{hour:"numeric",minute:"2-digit"});
  if(date.getFullYear()!==now.getFullYear())return date.toLocaleDateString([],{month:"short",day:"numeric",year:"numeric"});
  return date.toLocaleDateString([],{month:"short",day:"numeric"});
}
function relativeTime(value){
  if(!value)return "";const s=Math.round((Date.now()-Date.parse(value))/1000);
  if(!Number.isFinite(s))return "";if(s<60)return "just now";if(s<3600)return Math.floor(s/60)+"m ago";
  if(s<86400)return Math.floor(s/3600)+"h ago";return fmtDate(value,true);
}
function sizeLabel(n){n=Number(n);if(!Number.isFinite(n)||n<0)return "";if(n<1024)return n+" B";if(n<1048576)return Math.round(n/1024)+" KB";return(n/1048576).toFixed(1)+" MB"}
function statusKind(account){
  const s=String(account.status||"").toLowerCase();
  if(account.error||/error|failed|offline|disconnected|reauth/.test(s))return "bad";
  if(/syncing|connecting|pending|waiting/.test(s))return "working";
  if(/connected|online|ready|synced|success|active|demo|ok/.test(s)||account.last_sync)return "good";return "";
}
function showToast(message,error=false){
  const toast=$("toast");toast.textContent=String(message);toast.classList.toggle("error",error);toast.hidden=false;
  clearTimeout(toastTimer);toastTimer=setTimeout(()=>toast.hidden=true,error?8000:3800);
}
function showInline(element,message=""){element.textContent=String(message);element.hidden=!message}
function setBusy(element,value){element.disabled=value;element.classList.toggle("spin",value&&element.id==="refresh")}
async function api(path,options={}){
  if(!token)throw new Error("Open Harbor Mail from its local launcher to start an authorized session.");
  const headers={"X-Harbor-Token":token};
  const req={method:options.method||"GET",headers,cache:"no-store",credentials:"same-origin",signal:options.signal};
  if(options.body!==undefined){headers["Content-Type"]="application/json";req.body=JSON.stringify(options.body)}
  const res=await fetch(path,req);if(res.ok&&options.blob)return res.blob();
  let data;try{data=await res.json()}catch(_){throw new Error(res.ok?"The local service returned an unexpected response.":"The local service could not complete that request.")}
  if(!res.ok||data?.ok===false){const err=new Error(data?.error||"Request failed ("+res.status+").");err.status=res.status;throw err}
  return data;
}
function chooseTheme(name){
  const choice=["light","dark","ocean","sand","auto"].includes(name)?name:"auto";
  try{localStorage.setItem("harbor-theme",choice)}catch(_){}
  document.documentElement.dataset.theme=choice==="auto"?(matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light"):choice;
  document.querySelectorAll("[data-theme-choice]").forEach(n=>{const active=n.dataset.themeChoice===choice;n.classList.toggle("active",active);n.setAttribute("aria-pressed",String(active))});
}
function savedTheme(){try{return localStorage.getItem("harbor-theme")||"auto"}catch(_){return "auto"}}
chooseTheme(savedTheme());
matchMedia("(prefers-color-scheme: dark)").addEventListener("change",()=>{if(savedTheme()==="auto")chooseTheme("auto")});
document.querySelectorAll("[data-theme-choice]").forEach(b=>b.addEventListener("click",()=>chooseTheme(b.dataset.themeChoice)));
function closeMobileMenu(){document.body.classList.remove("sidebar-open");$("mobileBackdrop").hidden=true}
function selectFolder(next){resetRefine();closeReader();folder=next;$("jobFilter").value="";if(next!=="jobs"&&!smart.isSmart(next))selectedAccount="";if(next==="focus")order="priority";filter="all";query="";$("search").value="";closeMobileMenu();renderAll(true)}
function selectAccount(id){resetRefine();closeReader();selectedAccount=selectedAccount===id?"":id;if(folder!=="jobs"&&!smart.isSmart(folder))folder="inbox";filter="all";query="";$("search").value="";closeMobileMenu();renderAll(true)}
function setStatus(message,kind=""){const n=$("connection");n.className="connection "+kind;n.lastElementChild.textContent=message;n.title=message}
function renderStatus(){
  $("demoTop").hidden=!state.demo;
  if(!connected){setStatus("Local server unavailable","down");return}
  if(state.demo){setStatus("Demo workspace","warn");return}
  if(!state.accounts.length){setStatus("No accounts connected");return}
  const bad=state.accounts.filter(a=>statusKind(a)==="bad").length;
  const good=state.accounts.filter(a=>statusKind(a)==="good").length;
  const syncing=state.accounts.filter(a=>statusKind(a)==="working").length;
  if(bad)setStatus(bad+(bad===1?" account needs attention":" accounts need attention"),"warn");
  else if(syncing)setStatus("Synchronizing…","warn");else if(good>0)setStatus("Live sync on","live");else setStatus("Accounts configured");
}
function renderSidebar(){
  document.querySelectorAll("[data-folder]").forEach(b=>{
    const active=(!selectedAccount||smart.isSmart(folder)||folder==="jobs")&&b.dataset.folder===folder;
    b.classList.toggle("active",active);b.setAttribute("aria-current",active?"page":"false");
    if(smart.isSmart(b.dataset.folder)){
      const count=state.messages.filter(m=>(!selectedAccount||m.account_id===selectedAccount)&&smart.matches(m,b.dataset.folder)).length;
      b.querySelector(".smart-count").textContent=count?String(count):"";
    }
  });
  const due=Jobs.list(state,"","Due").length;
  $("dueCount").textContent=due||"";
  $("quickJobs").title=due?due+" follow-ups due":"Job search";
  $("jobsCount").textContent=Jobs.list(state,selectedAccount).length||"";
  const unread=state.messages.filter(m=>m.folder==="inbox"&&!m.read).length;
  const starred=state.messages.filter(m=>m.starred&&m.folder!=="trash").length;
  $("inboxCount").textContent=unread?String(unread):"";$("unreadCount").textContent=unread?String(unread):"";$("starredCount").textContent=starred?String(starred):"";
  const list=$("accountList");list.replaceChildren();
  for(const account of state.accounts){
    const row=el("button","account-filter"+(selectedAccount===account.id?" active":""));
    row.title=account.error||account.email||accountName(account);row.setAttribute("aria-pressed",String(selectedAccount===account.id));row.append(providerBadge(account.provider));
    const words=el("span","account-text");words.append(el("span","account-name",accountName(account)),el("span","account-email",account.email));
    row.append(words,el("span","account-status "+statusKind(account)));row.addEventListener("click",()=>selectAccount(account.id));list.append(row);
  }
  $("emptyAdd").hidden=!!state.accounts.length;$("addAccountSide").disabled=state.demo;$("emptyAdd").disabled=state.demo;
  $("demoToggle").lastElementChild.textContent=state.demo?"Exit sample inbox":"Try sample inbox";
  const last=state.last_sync||state.accounts.map(a=>a.last_sync).filter(Boolean).sort().slice(-1)[0];
  $("syncNote").textContent=state.demo?"Sample messages · no live mail":last?"Last refresh "+relativeTime(last):"Local workspace";
}
function filteredMessages(){
  let out=state.messages.filter(m=>!selectedAccount||m.account_id===selectedAccount);
  if(folder==="jobs")out=Jobs.list(state,selectedAccount,$("jobFilter").value);
  else if(folder==="unread")out=out.filter(m=>m.folder==="inbox"&&!m.read);
  else if(folder==="starred")out=out.filter(m=>m.starred&&m.folder!=="trash");else if(smart.isSmart(folder))out=out.filter(m=>smart.matches(m,folder));else out=out.filter(m=>m.folder===folder);
  const f=refinements(),count=Object.values(f).filter(Boolean).length;
  $("filterMore").textContent=count?"Filters ("+count+")":"Filters";
  $("filterMore").classList.toggle("active",!!count);
  if(count)out=out.filter(m=>Organize.refine(m,f));
  if(filter==="unread")out=out.filter(m=>!m.read);
  if(query){
    const q=query.toLowerCase();out=out.filter(m=>[state.jobs?.[m.id]?.role,state.jobs?.[m.id]?.notes,m.sender,m.sender_email,m.subject,m.snippet,address(m.to),getAccount(m.account_id)?.email,accountName(getAccount(m.account_id))].some(x=>String(x||"").toLowerCase().includes(q)));
  }
  return out.sort((a,b)=>(folder==="jobs"?Number(Jobs.due(state.jobs[b.id]))-Number(Jobs.due(state.jobs[a.id])):0)||smart.compare(a,b,order));
}
function renderMessages(resetScroll=false){
  const list=$("messages"),scroll=resetScroll?0:list.scrollTop,account=getAccount(selectedAccount);
  $("jobFilters").hidden=folder!=="jobs";
  $("dueOnly").textContent=Jobs.list(state,selectedAccount,"Due").length+" due";
  $("dueOnly").classList.toggle("active",$("jobFilter").value==="Due");
  $("search").placeholder=folder==="jobs"?"Search roles, notes and mail":"Search emails";
  $("accountContext").textContent=account?accountName(account).toUpperCase()+" ACCOUNT":"ALL ACCOUNTS";
  $("folderTitle").textContent=account&&folder==="inbox"?"Inbox":folderTitles[folder]||"Inbox";
  $("filterAll").classList.toggle("active",filter==="all");$("filterUnread").classList.toggle("active",filter==="unread");
  $("filterAll").setAttribute("aria-pressed",String(filter==="all"));$("filterUnread").setAttribute("aria-pressed",String(filter==="unread"));
  $("clearSearch").hidden=!query;$("sort").value=order;
  const messages=filteredMessages();$("resultCount").textContent=messages.length+(messages.length===1?" message":" messages");list.replaceChildren();
  if(!messages.length){
    const empty=el("div","mail-list-empty");empty.append(icon(query?"search":"inbox"));
    if(!state.accounts.length&&!state.demo){
      empty.append(el("strong","",connected?"Your inbox is ready":"Launch Harbor Mail"),el("p","",connected?"Connect an account and your messages will appear here.":"Start the local service from the Windows launcher."));
      if(connected)empty.append(button("secondary","Connect your first account","plus",()=>openAccount(),"Add account"));
    }else if(folder==="jobs"&&!query){empty.append(el("strong","","No matching job mail"),el("p","","Open any email and choose Track job to save a role, notes and a follow-up date."))}
    else if(query){empty.append(el("strong","","No matching messages"),el("p","","Try a different sender, subject, or search term."))}
    else{empty.append(el("strong","","Nothing here yet"),el("p","","Messages in this view will appear as they sync."))}
    list.append(empty);return;
  }
  const frag=document.createDocumentFragment();
  for(const m of messages){
    const a=getAccount(m.account_id),row=el("article","message-row"+(!m.read?" unread":"")+(m.id===selectedId?" selected":""));
    const stage=jobStage(m),job=state.jobs?.[m.id],due=Jobs.due(job);
    const classification=stage?{kind:due?"action":"priority",label:(job?"":"Suggested � ")+stage+(job?.due?" � "+(due?"Due ":"Follow up ")+job.due:"")}:m.folder==="inbox"?smart.badge(m):null;
    if(stage)row.dataset.stage=stage;
    if(classification)row.classList.add("smart-"+classification.kind);
    row.setAttribute("role","listitem");row.tabIndex=0;row.setAttribute("aria-label",(m.read?"":"Unread, ")+(m.sender||m.sender_email||"Sender")+", "+(m.subject||"No subject"));
    const head=el("div","message-head");
    const sender=m.folder==="sent"?(address(m.to)||m.sender||m.sender_email||"Recipient"):(m.sender||m.sender_email||"Unknown sender");
    head.append(el("span","unread-indicator"),el("span","message-sender",sender),el("time","message-time",fmtDate(m.date)));
    const meta=el("div","message-meta"),tag=el("div","account-tag");
    tag.append(providerDot(a?.provider),el("span","",state.demo?"Sample · "+accountName(a):accountName(a)));
    const actions=el("div","message-meta-actions");
    if(m.has_attachments){const paper=icon("clip");paper.setAttribute("aria-label","Attachment");actions.append(paper)}
    const star=button("star-small"+(m.starred?" active":""),m.starred?"Remove star":"Star message","star",e=>{e.stopPropagation();doAction(m.id,"star",!m.starred)});
    star.setAttribute("aria-pressed",String(!!m.starred));actions.append(star);meta.append(tag,actions);
    row.append(head,el("div","message-subject",m.subject||"(No subject)"),el("div","message-snippet",m.snippet||"Open message"));
    if(folder==="jobs"&&job?.role)row.append(el("strong","job-role",job.role));
    if(m.missing){star.hidden=true;row.append(el("span","job-role","Saved summary � edit details"))}
    if(classification){const badge=el("span","smart-badge "+classification.kind,classification.label);badge.title="Suggested category based on message information";if(stage){badge.title="Edit job tracking";const edit=button("job-edit","Edit job tracking","compose",e=>{e.stopPropagation();showJob(m)});meta.insertBefore(badge,actions);actions.prepend(edit)}else meta.insertBefore(badge,actions)}
    row.append(meta);
    row.addEventListener("click",()=>m.missing?showJob(m):openMessage(m.id));row.addEventListener("keydown",e=>{if((e.key==="Enter"||e.key===" ")&&e.target===row){e.preventDefault();m.missing?showJob(m):openMessage(m.id)}});
    frag.append(row);
  }
  list.append(frag);list.scrollTop=scroll;
}
function renderMessageBody(m,record){
  const body=$("readerBody"),options=$("readingOptions"),remote=$("remoteImages");
  if(readerView.record!==record){readerView={record,plain:false,remote:false,rendered:null}}
  const rich=!loadingDetail&&typeof record?.html==="string"&&!!record.html;
  options.hidden=!rich;remote.hidden=!rich||readerView.plain||!record.remote_image_count;
  $("togglePlain").textContent=readerView.plain?"Formatted view":"Plain text";
  $("readerFormatNote").textContent=readerView.plain?"Plain-text message":"Formatted message · isolated viewer";
  $("toggleImages").textContent=readerView.remote?"Hide images":"Show images";
  $("remoteImageTitle").textContent=readerView.remote?"External images enabled for this message":"External images blocked ("+(record?.remote_image_count||0)+")";
  const key=loadingDetail?"loading:"+m.id:rich&&!readerView.plain?"rich:"+readerView.remote:"text:"+m.id+":"+(record?.body||m.snippet||"");
  if(readerView.rendered===key)return;
  readerView.rendered=key;body.replaceChildren();body.classList.toggle("loading",loadingDetail);body.classList.toggle("rich-body",rich&&!readerView.plain);
  if(loadingDetail){body.textContent="Loading message.";return}
  if(!rich||readerView.plain){body.textContent=record?.load_error?(m.snippet||"Message preview unavailable."):record?.body||(record?.body===""?"(No text content)":m.snippet||"Message body unavailable.");return}
  const frame=document.createElement("iframe");frame.title="Formatted email content";
  frame.setAttribute("sandbox","allow-popups allow-popups-to-escape-sandbox");
  frame.setAttribute("referrerpolicy","no-referrer");frame.className="email-frame";
  // Only the server sanitizer creates the image attribute. The iframe has no
  // same-origin capability, scripts, forms or top-level navigation.
  const html=readerView.remote?record.html.replace(/ data-harbor-remote-src="([^"]*)"/g,' src="$1"'):record.html;
  const imgPolicy=readerView.remote?"data: https:":"data:";
  frame.srcdoc='<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src '+imgPolicy+'; style-src \'unsafe-inline\'; script-src \'none\'; connect-src \'none\'; object-src \'none\'; frame-src \'none\'; form-action \'none\'; base-uri \'none\'"><meta name="referrer" content="no-referrer"><style>html{background:#fff;color:#202630;color-scheme:light}body{margin:0;padding:16px;font:14px/1.6 Arial,sans-serif;overflow-wrap:anywhere}img{max-width:100%!important;height:auto!important}img[data-harbor-remote-src]{display:inline-block;min-height:20px;min-width:20px;background:#e9edf0;color:#56616c;border:1px dashed #a9b4be}table{max-width:100%}pre{white-space:pre-wrap}a{color:#196d87}</style></head><body>'+html+'</body></html>';
  body.append(frame);
}
function renderReader(){
  const m=getMessage(selectedId)||(detail?.id===selectedId?detail:null);
  $("readerEmpty").hidden=!!m;$("readerContent").hidden=!m;$("readerConnect").hidden=state.demo||!!state.accounts.length;
  if(!m){
    $("readerBody").replaceChildren();readerView={record:null,plain:false,remote:false,rendered:null};
    document.body.classList.remove("reader-open");
    const empty=$("readerEmpty");empty.querySelector("h2").textContent=state.accounts.length?"Your reading space":"All your mail. One place.";
    empty.querySelector("p").textContent=state.accounts.length?"Choose a message from the list to read, organize, and respond.":"Connect your first account to get started, or explore the sample inbox.";return;
  }
  const record=detail?.id===m.id?detail:null, account=getAccount(m.account_id);
  const issue=record?.load_error||record?.attachments_error||(loadingDetail&&readSlow?"Still loading from "+(providerTitles[account?.provider]||"your provider")+". You can select another message while this loads.":"");
  $("readerLoadStatus").hidden=!issue;$("readerLoadText").textContent=issue;
  $("retryMessage").hidden=loadingDetail||!issue;
  $("readerProvider").replaceChildren(providerDot(account?.provider),el("span","",(state.demo?"Sample message · ":"")+accountName(account)));
  $("trackJob").hidden=!getMessage(m.id);
  $("trackJob").lastElementChild.textContent=state.jobs?.[m.id]&&jobStage(m)?jobStage(m)+" � Edit":"Track job";
  renderRelated(m);
  $("readerSubject").textContent=m.subject||"(No subject)";
  const name=m.sender||m.sender_email||"?";
  $("readerAvatar").textContent=name.replace(/^[^\p{L}\p{N}]+/u,"").split(/[\s@.]+/).slice(0,2).map(v=>v[0]||"").join("").toUpperCase().slice(0,2)||"?";
  $("readerFrom").textContent=m.sender||m.sender_email||"Unknown sender";$("readerEmail").textContent=m.sender_email||"";
  const recipient=address(record?.to||m.to);$("readerTo").textContent=recipient?"To: "+recipient:"";$("readerDate").textContent=fmtDate(m.date,true);
  $("readerStar").classList.toggle("active",!!m.starred);$("readerStar").setAttribute("aria-pressed",String(!!m.starred));$("readerStar").lastElementChild.textContent=m.starred?"Unstar":"Star";
  $("readerMark").lastElementChild.textContent=m.read?"Unread":"Read";
  $("readerArchive").hidden=m.folder==="archive"||m.folder==="trash";$("readerTrash").hidden=m.folder==="trash";$("readerRestore").hidden=m.folder!=="archive"&&m.folder!=="trash";
  const replyEnabled=!loadingDetail&&!record?.load_error&&!!account&&!!getMessage(m.id)&&!!(m.sender_email||record?.reply_to);
  $("readerReply").disabled=!replyEnabled;$("replyFooterButton").disabled=!replyEnabled;
  renderMessageBody(m,record);
  const attachments=$("readerAttachments"),files=Array.isArray(record?.attachments)?record.attachments:[];
  attachments.hidden=!files.length;attachments.replaceChildren();
  for(const file of files){
    const item=button("attachment-button","Download "+(file.name||"attachment"),"download",()=>downloadAttachment(m.id,file));
    item.append(el("span","attach-name",file.name||"Attachment"),el("span","attachment-size",sizeLabel(file.size)));attachments.append(item);
  }
}
function renderSettingsAccounts(){
  if(!$("settingsDialog").open)return;const list=$("settingsAccounts");list.replaceChildren();$("settingsAdd").disabled=state.demo;
  if(!state.accounts.length){list.append(el("p","settings-empty","No accounts are connected. Add Gmail, iCloud, Outlook, or Proton Mail."));return}
  for(const a of state.accounts){
    const row=el("div","settings-account");row.append(providerBadge(a.provider));
    const info=el("div","settings-details");const status=state.demo?"Demo":a.status||"Configured";
    info.append(el("strong","",accountName(a)),el("span","",a.email),el("span","",String(status)+(a.last_sync?" · "+relativeTime(a.last_sync):"")));
    if(a.error)info.append(el("span","err",a.error));row.append(info);
    if(!state.demo){
      const actions=el("div","account-actions");
      if(a.provider==="gmail")actions.append(button("reconnect","Reconnect "+a.email,null,()=>openAccount("gmail",a),"Reconnect"));
      actions.append(button("disconnect","Disconnect "+a.email,null,()=>removeAccount(a),"Disconnect"));row.append(actions);
    }
    list.append(row);
  }
}
function renderAll(resetScroll=false){
  if(selectedAccount&&!getAccount(selectedAccount))selectedAccount="";
  renderStatus();renderSidebar();renderMessages(resetScroll);renderReader();renderSettingsAccounts();renderBoard();$("compose").disabled=!state.accounts.length;
}
async function refreshState(){
  if(phoneMode&&!token)return false;
  if(refreshPromise)return refreshPromise;
  refreshPromise=(async()=>{
    try{
      const data=await api("/api/state");
      if(!Array.isArray(data.accounts)||!Array.isArray(data.messages))throw new Error("Invalid mailbox data received.");
      if(!!data.demo!==state.demo){$("board").close();$("jobEditor").close();readController?.abort();selectedId="";detail=null;selectedAccount="";loadingDetail=false;readSlow=false;readSequence++;recentDetails.clear()}
      Object.assign(state,data);
      for(const [id,item] of recentDetails)if(item.expires<=Date.now()||!getMessage(id))recentDetails.delete(id);
      if(detail&&!getAccount(detail.account_id)){readController?.abort();selectedId="";detail=null;loadingDetail=false;readSlow=false;readSequence++}
      connected=true;renderAll();return true;
    }catch(err){connected=false;if(phoneMode&&err.status===403)pair();renderAll();if(!token&&!phoneMode)showToast(err.message,true);return false}
    finally{refreshPromise=null}
  })();
  return refreshPromise;
}
async function forceSync(){
  if($("refresh").disabled)return;setBusy($("refresh"),true);
  try{
    if(state.demo){await refreshState();showToast("Demo inbox refreshed.")}
    else{await api("/api/sync",{method:"POST",body:{}});await refreshState();showToast("Account refresh requested.")}
  }catch(err){showToast(err.message,true)}finally{setBusy($("refresh"),false)}
}
function rememberDetail(id,result){
  if(result.attachments_error)return;
  const size=(String(result.html||"").length+String(result.body||"").length)*2;
  if(size>12*1024*1024)return;
  recentDetails.delete(id);recentDetails.set(id,{result,size,expires:Date.now()+120000});
  while(recentDetails.size>6||[...recentDetails.values()].reduce((n,x)=>n+x.size,0)>16*1024*1024)recentDetails.delete(recentDetails.keys().next().value);
}
async function openMessage(id,force=false){
  const m=getMessage(id)||(detail?.id===id?detail:null);if(!m)return;
  if(!force&&selectedId===id&&(loadingDetail||detail?.id===id&&!detail.load_error)){document.body.classList.add("reader-open");return}
  readController?.abort();readSlow=false;
  document.querySelector(".reader-scroll")?.scrollTo(0,0);
  selectedId=id;detail={...m,load_error:"",attachments_error:""};loadingDetail=true;document.body.classList.add("reader-open");renderMessages();renderReader();
  const seq=++readSequence,controller=new AbortController();readController=controller;
  let timedOut=false;
  const slowTimer=setTimeout(()=>{if(seq===readSequence&&loadingDetail){readSlow=true;renderReader()}},5000);
  const timeout=setTimeout(()=>{timedOut=true;controller.abort()},60000);
  try{
    const cached=recentDetails.get(id);
    const useCache=!force&&cached&&cached.expires>Date.now()&&!!getMessage(id);
    const result=useCache?cached.result:await api("/api/message?id="+encodeURIComponent(id),{signal:controller.signal});
    if(seq!==readSequence||selectedId!==id)return;
    rememberDetail(id,result);
    detail={...m,load_error:"",attachments_error:"",...result,id};loadingDetail=false;readSlow=false;renderReader();
    const current=getMessage(id);if(current&&!current.read)void doAction(id,"read",true,true);
  }catch(err){
    if(seq!==readSequence||selectedId!==id)return;
    loadingDetail=false;readSlow=false;detail={...m,id,html:"",body:"",load_error:timedOut?"The mail provider took too long to respond. Try loading this message again.":"Could not load this message. "+err.message,attachments:[]};renderReader();
  }finally{clearTimeout(slowTimer);clearTimeout(timeout);if(readController===controller)readController=null}
}
function closeReader(){readController?.abort();selectedId="";detail=null;loadingDetail=false;readSlow=false;readSequence++;document.body.classList.remove("reader-open");renderMessages();renderReader()}
async function doAction(id,action,value,quiet=false){
  const m=getMessage(id);if(!m)return;
  const prop=action==="star"?"starred":action==="read"?"read":"folder",previous=m[prop];
  m[prop]=value;renderAll();
  try{
    const result=await api("/api/action",{method:"POST",body:{id,action,value}});if(result?.error)throw new Error(result.error);
    if(action==="move"){recentDetails.delete(id);if(selectedId===id)closeReader()}await refreshState();
    if(!quiet){
      const msg=action==="move"?(value==="inbox"?"Moved to inbox.":value==="archive"?"Message archived.":"Moved to trash."):action==="star"?(value?"Message starred.":"Star removed."):value?"Marked as read.":"Marked as unread.";showToast(msg);
    }
  }catch(err){m[prop]=previous;renderAll();await refreshState();showToast(err.message,true)}
}
async function downloadAttachment(id,file){
  try{
    const blob=await api("/api/attachment?id="+encodeURIComponent(id)+"&part="+encodeURIComponent(file.id),{blob:true});
    const url=URL.createObjectURL(blob),link=document.createElement("a");link.href=url;link.download=String(file.name||"attachment").replace(/[\\/]/g,"_");
    document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),30000);
  }catch(err){showToast(err.message,true)}
}
function openSettings(){if(!$("settingsDialog").open)$("settingsDialog").showModal();chooseTheme(savedTheme());renderSettingsAccounts()}
async function removeAccount(a){
  if(!confirm("Disconnect "+a.email+" from Harbor Mail? Your provider mailbox will not be deleted."))return;
  try{await api("/api/accounts?id="+encodeURIComponent(a.id),{method:"DELETE"});recentDetails.clear();if((getMessage(selectedId)||detail)?.account_id===a.id)closeReader();await refreshState();showToast("Account disconnected.")}
  catch(err){showToast(err.message,true)}
}
async function toggleDemo(){
  if(!state.demo&&state.accounts.length&&!confirm("Switch to the sample inbox? Your connected accounts remain saved."))return;
  try{
    await api("/api/demo",{method:"POST",body:{enabled:!state.demo}});
    closeReader();selectedAccount="";folder="inbox";query="";$("search").value="";await refreshState();closeMobileMenu();
    showToast(state.demo?"Sample inbox enabled. No live email will be sent.":"Returned to your live workspace.");
  }catch(err){showToast(err.message,true)}
}
function writeGuide(text,linkLabel="",href=""){
  const guide=$("accountGuide");guide.replaceChildren(document.createTextNode(text));
  if(linkLabel&&href){const link=el("a","",linkLabel);link.href=href;link.target="_blank";link.rel="noopener noreferrer";guide.append(document.createTextNode(" "),link)}
}
function updateProvider(){
  const provider=currentProvider,gmail=provider==="gmail",outlook=provider==="outlook",proton=provider==="proton";
  document.querySelectorAll("[data-provider]").forEach(b=>{b.classList.toggle("active",b.dataset.provider===provider);b.setAttribute("aria-pressed",String(b.dataset.provider===provider))});
  $("authField").hidden=!gmail;
  const oauth=outlook||(gmail&&$("accountAuth").value==="oauth");
  $("oauthFields").hidden=!oauth;$("secretField").hidden=outlook;$("passwordField").hidden=oauth;$("bridgeFields").hidden=!proton;
  $("usernameField").hidden=!(provider==="icloud"||proton);
  $("accountPassword").required=!oauth;$("accountClientId").required=oauth;$("accountClientSecret").required=oauth&&gmail;
  $("bridgeCert").required=proton;$("bridgeImapPort").required=proton;$("bridgeSmtpPort").required=proton;
  $("passwordLabel").textContent=proton?"Proton Bridge password":"App-specific password";
  $("clientIdLabel").textContent=outlook?"Microsoft application (client) ID":"Google OAuth client ID";
  $("connectSubmit").textContent=oauth?"Continue to sign-in":reconnectId?"Update connection":"Connect account";
  $("accountPassword").placeholder=proton?"Copy the Bridge-generated password":gmail?"Paste all 16 characters":"Enter the app password";
  if(gmail&&oauth)writeGuide("Use your own Google Cloud Desktop OAuth client ID and secret. Add your Gmail account as a test user if required. You’ll authorize Harbor Mail in your browser.","Google Cloud credentials","https://console.cloud.google.com/apis/credentials");
  else if(gmail)writeGuide("Open Google app passwords while signed into this exact Gmail account. Generate a new 16-character app password for Harbor Mail, then paste the entire code (spaces are fine). Do not use your regular password. If Google rejects a fresh app password, select Google OAuth instead.","Google app passwords","https://myaccount.google.com/apppasswords");
  else if(provider==="icloud")writeGuide("Sign in to your Apple Account, generate an app-specific password, and paste it here. If authentication fails, try your full iCloud email as the IMAP username.","Apple Account","https://account.apple.com/");
  else if(outlook)writeGuide("Register a Microsoft identity application that supports your account type. Enable public-client flows and delegated Microsoft Graph Mail.ReadWrite and Mail.Send permissions; copy the application (client) ID. You’ll sign in using a device verification code.","App registrations","https://entra.microsoft.com/#view/Microsoft_AAD_RegisteredApps/ApplicationsListBlade");
  else writeGuide("Install and sign in to Proton Mail Bridge (included with eligible paid plans), keep it running, then copy its displayed IMAP/SMTP settings. Export the Bridge public TLS certificate for a trusted local connection.","Proton Mail Bridge","https://proton.me/mail/bridge");
}
function openAccount(provider="gmail",existing=null){
  if(state.demo){showToast("Exit the sample inbox before connecting real accounts.");return}
  if($("settingsDialog").open)$("settingsDialog").close();
  $("accountForm").reset();resetSecrets();currentProvider=provider;reconnectId=existing?.id||"";
  $("accountDialogTitle").textContent=existing?"Reconnect Gmail":"Connect your account";
  $("providerPicker").hidden=!!existing;$("accountEmail").readOnly=!!existing;
  if(existing){$("accountEmail").value=existing.email;$("accountLabel").value=existing.label||"";$("accountAuth").value=existing.auth==="oauth"?"oauth":"password"}
  showInline($("accountError"));updateProvider();closeMobileMenu();
  if(!$("accountDialog").open)$("accountDialog").showModal();
}
function resetSecrets(){$("accountPassword").value="";$("accountClientSecret").value="";$("bridgeCert").value=""}
async function submitAccount(e){
  e.preventDefault();
  const outlook=currentProvider==="outlook",proton=currentProvider==="proton";
  const auth=outlook||(currentProvider==="gmail"&&$("accountAuth").value==="oauth")?"oauth":"password";
  const payload={provider:currentProvider,email:$("accountEmail").value.trim(),label:$("accountLabel").value.trim(),auth};
  const replacing=!!reconnectId;if(replacing)payload.id=reconnectId;
  if(auth==="oauth"){payload.client_id=$("accountClientId").value.trim();if(!outlook)payload.client_secret=$("accountClientSecret").value.trim()}
  else{
    payload.password=$("accountPassword").value.trim();if(currentProvider==="icloud"||proton)payload.imap_username=$("accountUsername").value.trim();
    if(proton){
      payload.imap_port=Number($("bridgeImapPort").value);payload.smtp_port=Number($("bridgeSmtpPort").value);payload.bridge_mode=$("bridgeMode").value;payload.bridge_cert=$("bridgeCert").value.trim();
      if(/PRIVATE KEY/.test(payload.bridge_cert)||!payload.bridge_cert.includes("BEGIN CERTIFICATE")){showInline($("accountError"),"Paste only the exported public TLS certificate, beginning with -----BEGIN CERTIFICATE-----. Never paste a private key.");return}
    }
  }
  setBusy($("connectSubmit"),true);showInline($("accountError"));
  try{
    const result=await api(replacing?"/api/accounts/reconnect":"/api/accounts",{method:"POST",body:payload});if(result?.error)throw new Error(result.error);
    resetSecrets();$("accountDialog").close();
    if(result.pending_id)openAuthFlow(result);else{await refreshState();showToast(replacing?"Connection updated. Gmail will sync again shortly.":"Account configured. Initial sync may take a moment.")}
  }catch(err){showInline($("accountError"),err.message)}finally{setBusy($("connectSubmit"),false)}
}
function openAuthFlow(result){
  pendingAuth=result;
  $("authMessage").textContent=result.message||(result.authorization_url?"Open Google sign-in in your browser, select the matching account, and grant the requested permissions. You can return here when finished.":"Open Microsoft sign-in, enter the verification code, and approve the requested permissions.");
  $("deviceCode").hidden=!result.user_code;$("deviceCodeValue").textContent=result.user_code||"";
  $("openAuth").hidden=false;$("authWaiting").hidden=false;$("authWaiting").lastChild.textContent=" Waiting for authorization…";showInline($("authError"));
  if(!$("authDialog").open)$("authDialog").showModal();scheduleAuthPoll();
}
function scheduleAuthPoll(){clearTimeout(authTimer);if(pendingAuth)authTimer=setTimeout(pollAuth,2200)}
async function pollAuth(){
  if(!pendingAuth)return;const current=pendingAuth;
  try{
    const result=await api("/api/auth-status?id="+encodeURIComponent(current.pending_id));if(pendingAuth!==current)return;
    if(result.status==="success"||result.status==="complete"){pendingAuth=null;if($("authDialog").open)$("authDialog").close();await refreshState();showToast("Account authorized. Synchronizing your mailbox.")}
    else if(result.status==="error"||result.status==="failed"){pendingAuth=null;$("authWaiting").hidden=true;$("openAuth").hidden=true;showInline($("authError"),result.error||"Authorization did not complete. Try connecting again.")}
    else scheduleAuthPoll();
  }catch(err){if(pendingAuth!==current)return;$("authWaiting").lastChild.textContent=" Waiting for local service…";scheduleAuthPoll()}
}
function openProviderAuth(){
  if(!pendingAuth)return;const value=pendingAuth.authorization_url||pendingAuth.verification_uri;
  try{
    const url=new URL(value),allowed=["accounts.google.com","login.microsoftonline.com","microsoft.com","www.microsoft.com","login.live.com"];
    if(url.protocol!=="https:"||!allowed.includes(url.hostname))throw new Error("Unexpected provider sign-in address.");
    window.open(url.href,"_blank","noopener,noreferrer");
  }catch(err){showInline($("authError"),err.message)}
}
function populateComposeAccounts(current){
  const select=$("composeAccount");select.replaceChildren();
  for(const a of state.accounts){const option=el("option","",accountName(a)+" — "+(a.email||""));option.value=a.id;select.append(option)}
  if(current)select.value=current;if(select.selectedIndex<0&&select.options.length)select.selectedIndex=0;
}
function openCompose(message=null){
  if(!state.accounts.length){openAccount();return}
  $("composeForm").reset();composeFiles=[];renderComposeFiles();replyId="";showInline($("composeError"));
  $("composeTitle").textContent=message?"Reply to message":"New message";
  $("composeSubtitle").textContent=state.demo?"Sample inbox only. No real email will be sent.":"Send from your connected account.";
  $("sendButton").lastChild.textContent=state.demo?" Simulate send":" Send message";
  populateComposeAccounts(message?.account_id||selectedAccount);
  if(message){replyId=message.id;$("composeTo").value=(detail?.id===message.id?address(detail.reply_to):"")||message.sender_email||"";$("composeSubject").value=/^re:/i.test(message.subject||"")?message.subject:"Re: "+(message.subject||"(No subject)")}
  if(!$("composeDialog").open)$("composeDialog").showModal();
  if(message)$("composeBody").focus();else $("composeTo").focus();
}
function renderComposeFiles(){
  const list=$("composeAttachments");list.replaceChildren();
  composeFiles.forEach((file,index)=>{
    const item=el("div","compose-file");item.append(icon("clip"),el("span","",file.name+" · "+sizeLabel(file.size)),button("bare","Remove attachment","close",()=>{composeFiles.splice(index,1);renderComposeFiles()}));list.append(item);
  });
}
function readFileBase64(file){
  return new Promise((resolve,reject)=>{const reader=new FileReader();reader.onerror=()=>reject(new Error("Unable to read "+file.name));reader.onload=()=>resolve(String(reader.result).split(",")[1]||"");reader.readAsDataURL(file)});
}
async function submitCompose(e){
  e.preventDefault();showInline($("composeError"));setBusy($("sendButton"),true);
  try{
    const account_id=$("composeAccount").value,to=$("composeTo").value.trim(),subject=$("composeSubject").value.trim(),body=$("composeBody").value;
    if(!account_id||!to||!subject||!body.trim())throw new Error("Fill in the sender, recipient, subject, and message.");
    if(getAccount(account_id)?.provider==="outlook"&&composeFiles.some(f=>f.size>3000000))throw new Error("Outlook attachments must be 3 MB or smaller each in this version."); if(composeFiles.length>10)throw new Error("Attach up to ten files."); const attachments=await Promise.all(composeFiles.map(async file=>({name:file.name,type:file.type||"application/octet-stream",data:await readFileBase64(file)})));
    const payload={account_id,to,cc:$("composeCc").value.trim(),subject,body,attachments};if(replyId&&getMessage(replyId)?.account_id===account_id)payload.reply_id=replyId;
    const result=await api("/api/send",{method:"POST",body:payload});if(result?.error)throw new Error(result.error);
    $("composeDialog").close();composeFiles=[];$("composeForm").reset();replyId="";await refreshState();
    showToast(state.demo?"Sample message sent. No live email delivered.":(result.warning?"Message sent. "+result.warning:"Message sent."));
  }catch(err){showInline($("composeError"),err.message)}finally{setBusy($("sendButton"),false)}
}

document.querySelectorAll("[data-folder]").forEach(b=>b.addEventListener("click",()=>selectFolder(b.dataset.folder)));
document.querySelectorAll("[data-filter]").forEach(b=>b.addEventListener("click",()=>{filter=b.dataset.filter;renderMessages(true)}));
document.querySelectorAll("[data-provider]").forEach(b=>b.addEventListener("click",()=>{if(reconnectId)return;if(b.dataset.provider!==currentProvider)resetSecrets();currentProvider=b.dataset.provider;showInline($("accountError"));updateProvider()}));
$("accountAuth").addEventListener("change",()=>{resetSecrets();updateProvider()});
$("search").addEventListener("input",e=>{query=e.target.value.trim();renderMessages(true)});
$("clearSearch").addEventListener("click",()=>{query="";$("search").value="";renderMessages(true);$("search").focus()});
$("sort").addEventListener("change",()=>{order=$("sort").value;try{localStorage.setItem("harbor-sort",order)}catch(_){}renderMessages(true)});
$("togglePlain").addEventListener("click",()=>{readerView.plain=!readerView.plain;renderReader()});
$("toggleImages").addEventListener("click",()=>{readerView.remote=!readerView.remote;renderReader()});
$("retryMessage").addEventListener("click",()=>{if(selectedId)void openMessage(selectedId,true)});
$("refresh").addEventListener("click",forceSync);
["addAccountSide","emptyAdd","readerConnect","settingsAdd"].forEach(id=>$(id).addEventListener("click",()=>openAccount()));
["settings","manageAccounts"].forEach(id=>$(id).addEventListener("click",openSettings));
$("demoToggle").addEventListener("click",toggleDemo);
$("compose").addEventListener("click",()=>openCompose());
$("readerBack").addEventListener("click",closeReader);
$("readerClose").addEventListener("click",closeReader);
["readerReply","replyFooterButton"].forEach(id=>$(id).addEventListener("click",()=>{const m=getMessage(selectedId);if(m)openCompose(m)}));
$("readerStar").addEventListener("click",()=>{const m=getMessage(selectedId);if(m)doAction(m.id,"star",!m.starred)});
$("readerMark").addEventListener("click",()=>{const m=getMessage(selectedId);if(m)doAction(m.id,"read",!m.read)});
$("readerArchive").addEventListener("click",()=>doAction(selectedId,"move","archive"));
$("readerTrash").addEventListener("click",()=>{if(confirm("Move this message to Trash?"))doAction(selectedId,"move","trash")});
$("readerRestore").addEventListener("click",()=>doAction(selectedId,"move","inbox"));
$("accountForm").addEventListener("submit",submitAccount);
$("accountDialog").addEventListener("close",resetSecrets);
$("composeForm").addEventListener("submit",submitCompose);
$("openAuth").addEventListener("click",openProviderAuth);
$("copyCode").addEventListener("click",async()=>{try{await navigator.clipboard.writeText($("deviceCodeValue").textContent);showToast("Verification code copied.")}catch(_){showToast("Select and copy the displayed verification code.")}});
$("authDialog").addEventListener("close",()=>{if(pendingAuth)scheduleAuthPoll()});
$("composeFiles").addEventListener("change",e=>{
  const incoming=Array.from(e.target.files),combined=[...composeFiles,...incoming];
  if(combined.length>10||combined.some(f=>f.size>8*1024*1024)||combined.reduce((sum,f)=>sum+f.size,0)>10*1024*1024)showInline($("composeError"),"Attach up to ten files, 8 MB or smaller each, with no more than 10 MB combined.");
  else{composeFiles=combined;showInline($("composeError"));renderComposeFiles()}e.target.value="";
});
document.querySelectorAll(".close-dialog").forEach(b=>b.addEventListener("click",()=>b.closest("dialog")?.close()));
$("mobileMenu").addEventListener("click",()=>{const open=document.body.classList.toggle("sidebar-open");$("mobileBackdrop").hidden=!open});
$("mobileBackdrop").addEventListener("click",closeMobileMenu);
document.addEventListener("keydown",e=>{
  if(e.key==="Escape"&&!document.querySelector("dialog[open]")){if(document.body.classList.contains("sidebar-open"))closeMobileMenu();else if(selectedId)closeReader()}
  if((e.ctrlKey||e.metaKey)&&e.key==="k"&&!document.querySelector("dialog[open]")){e.preventDefault();closeReader();$("search").focus()}
});
function refinements(){
  return {from:$("fromFilter").value.trim(),since:$("sinceFilter").value,files:$("fileFilter").checked,star:$("starFilter").checked};
}
function resetRefine(){
  $("fromFilter").value=$("sinceFilter").value="";
  $("fileFilter").checked=$("starFilter").checked=false;
  $("refine").hidden=true;$("filterMore").setAttribute("aria-expanded","false");
}
$("filterMore").onclick=()=>{$("refine").hidden=!$("refine").hidden;$("filterMore").setAttribute("aria-expanded",String(!$("refine").hidden))};
$("resetFilters").onclick=()=>{resetRefine();renderMessages(true)};
$("refine").oninput=()=>renderMessages(true);
function renderRelated(m){
  const related=Organize.related(m,state.messages),panel=$("related");
  if(panel.dataset.message!==m.id){panel.open=false;panel.dataset.message=m.id}
  panel.hidden=!related.length;
  panel.querySelector("summary").textContent=related.length+" related "+(related.length===1?"message":"messages");
  $("relatedList").replaceChildren(...related.map(x=>button("linked-mail","Open "+x.subject,null,()=>openMessage(x.id),fmtDate(x.date)+" · "+(x.folder==="sent"?"You":x.sender)+" · "+(x.snippet||x.subject))));
}
function renderBoard(){
  const groups=Organize.groups(state),due=groups.filter(g=>Organize.matches(g,"Due","")).length;
  $("appCount").textContent=groups.length||"";
  $("dueCount").textContent=due||"";
  $("quickJobs").title=due?due+" applications due":"Applications";
  if(!$("board").open)return;
  const cards=$("boardCards"),visible=groups.filter(g=>Organize.matches(g,$("boardFilter").value,$("boardQuery").value));
  const signature=JSON.stringify([state.demo,visible.map(g=>[g.key,g.items.map(x=>[x.m.id,x.m.missing,x.j.updated,x.j.stage,x.j.due,x.j.notes])]),Jobs.today(),groups.length]);
  if(cards.signature===signature)return;
  cards.signature=signature;
  const expanded=new Set([...cards.querySelectorAll("details[open]")].map(n=>n.dataset.group));
  $("boardSummary").textContent=groups.filter(g=>g.stage!=="Closed").length+" active · "+due+" due · "+groups.filter(g=>g.stage==="Interview").length+" interviewing";
  const frag=document.createDocumentFragment();
  for(const g of visible){
    const card=el("article","application"),latest=g.items[0],overdue=Organize.matches(g,"Due","");
    card.dataset.stage=g.stage;
    const head=el("div","app-head");
    head.append(el("span","stage-pill",g.stage),el("span",overdue?"due-now":"next-date",g.due?(g.due===Jobs.today()?"Due today":(overdue?"Overdue · ":"Follow up · ")+g.due):g.stage==="Closed"?"":"No date"));
    card.append(head,el("h3","",g.title),el("p","last-contact",(latest.m.folder==="sent"?"To "+address(latest.m.to):latest.m.sender)+" · "+fmtDate(latest.m.date)));
    const timeline=el("details","timeline");timeline.dataset.group=g.key;timeline.open=expanded.has(g.key);
    timeline.append(el("summary","",g.items.length+(g.items.length===1?" email":" emails")+" and notes"));
    for(const {m,j} of g.items){
      const item=el("div","timeline-item");
      const open=button("linked-mail",m.missing?"Edit saved summary":"Open message",null,()=>{
        if(m.missing)showJob(m);else{$("board").close();selectFolder("jobs");openMessage(m.id)}
      },fmtDate(m.date)+" · "+m.subject);
      item.append(open,el("small","",accountName(getAccount(m.account_id))+(m.missing?" · Saved summary":"")));
      if(j.notes)item.append(el("p","",j.notes));
      item.append(button("edit-note","Edit tracking and notes",null,()=>showJob(m),"Edit notes"));
      timeline.append(item);
    }
    card.append(timeline);
    const controls=el("div","app-actions");
    controls.append(button("secondary","Edit application",null,()=>showJob(latest.m),"Edit"));
    if(g.stage!=="Closed"){
      const next=el("select","reschedule");next.setAttribute("aria-label","Schedule "+g.title);
      for(const [label,v] of [["Follow-up…",""],["Tomorrow","1"],["In 3 days","3"],["In a week","7"],["Clear date","clear"]])next.add(new Option(label,v));
      next.onchange=async()=>{
        if(!next.value)return;
        const j=latest.j;next.disabled=true;
        try{
          await api("/api/job",{method:"POST",body:{id:latest.m.id,role:j.role,notes:j.notes,stage:j.stage,due:next.value==="clear"?"":Organize.plus(Number(next.value)),expected:j.updated||""}});
          if(refreshPromise)await refreshPromise;await refreshState();
        }catch(e){alert(e.message);next.value=""}finally{next.disabled=false}
      };
      controls.append(next);
      const target=g.items.find(({m})=>!m.missing&&m.folder!=="sent"&&m.sender_email);
      if(target)controls.append(button("primary","Review a follow-up draft",null,async e=>{
        const btn=e.currentTarget;btn.disabled=true;
        let recipient;
        try{
          const result=await api("/api/message?id="+encodeURIComponent(target.m.id),{signal:AbortSignal.timeout(45000)});
          recipient=address(result.reply_to)||target.m.sender_email;
        }catch(_){if($("board").open)alert("Could not check the reply address. Open the email and retry.");return}
        finally{btn.disabled=false}
        if(!$("board").open||!btn.isConnected||!getMessage(target.m.id))return;
        $("board").close();openCompose(target.m);$("composeTo").value=recipient;
        $("composeBody").value="Hello,\n\nI wanted to follow up on "+(latest.j.role||"my application")+". Is there an update on the next steps or the hiring timeline? I’m happy to provide any additional information.\n\nThank you,\n";
        $("composeBody").focus();
      },"Draft reply"));
    }
    card.append(controls);frag.append(card);
  }
  if(!visible.length)frag.append(el("p","board-empty",groups.length?"No applications match these filters.":"Choose Review job mail, then use the pencil beside an email to track your first application."));
  cards.replaceChildren(frag);
}
function openBoard(){
  $("boardQuery").value="";$("boardFilter").value="";$("board").showModal();renderBoard();
}
$("pipeline").onclick=()=>{closeMobileMenu();openBoard()};
$("boardFilter").onchange=renderBoard;
$("boardQuery").oninput=renderBoard;
$("reviewJobs").onclick=()=>{$("board").close();selectedAccount="";selectFolder("jobs")};
$("linkRole").onchange=()=>{$("jobRole").value=$("linkRole").value;$("jobRole").onchange()};
$("jobRole").onchange=()=>{
  const role=Organize.key($("jobRole").value);
  const match=Object.entries(state.jobs).find(([id,j])=>id!==editingJob&&role&&Organize.key(j.role)===role&&j.stage!=="Ignore");
  $("linkRole").value=match?match[1].role:"";
  if(match){$("jobStage").value=match[1].stage;$("jobDate").value=match[1].due}
};


let editingJob="",editingVersion="";
function jobStage(m){const j=state.jobs?.[m.id];return j?.stage==="Ignore"?"":j?.stage||Jobs.suggest(m)}
function showJob(m){
  editingJob=m.id;editingVersion=state.jobs[m.id]?.updated||"";
  const roles=Organize.groups(state).filter(g=>g.items[0].j.role);
  $("linkLabel").hidden=!roles.length;
  $("linkRole").replaceChildren(new Option("New or separate application",""),...roles.map(g=>new Option(g.title,g.title)));
  $("linkRole").value=state.jobs[m.id]?.role||"";
  const j=state.jobs?.[m.id];
  $("jobSubject").textContent=m.subject;
  $("jobContext").textContent=(m.missing?"Saved summary · Outside recent mail · ":"")+m.sender+" · "+fmtDate(m.date,true)+(m.missing?" — "+m.snippet:"");
  $("jobRole").value=j?.role||"";
  $("jobNotes").value=j?.notes||"";
  $("jobStage").value=jobStage(m)||"Applied";
  $("jobDate").value=j?.due||"";
  $("jobIgnore").hidden=!!j;
  $("jobRemove").hidden=!j;
  $("jobRemove").textContent=j?.stage==="Ignore"?"Restore":"Stop tracking";
  $("jobError").textContent="";
  $("jobEditor").showModal();
}
async function saveJob(stage){
  const id=editingJob;
  if(stage==="Remove"&&state.jobs?.[id]?.stage!=="Ignore"&&!confirm("Remove the saved job notes and follow-up? Your email will stay in its mailbox."))return;
  try{
    if(!["Remove","Ignore"].includes(stage)){
      const role=Organize.key($("jobRole").value);
      const linked=Object.entries(state.jobs).filter(([key,j])=>key!==id&&role&&j.stage!=="Ignore"&&Organize.key(j.role)===role&&(j.stage!==stage||j.due!==$("jobDate").value));
      if(linked.length&&!confirm("Update the stage and follow-up date on "+linked.length+" other linked message(s)?"))return;
    }
    $("jobSave").disabled=true;
    await api("/api/job",{method:"POST",body:{id,stage,expected:editingVersion,role:$("jobRole").value,due:$("jobDate").value,notes:$("jobNotes").value}});
    $("jobEditor").close();
    if(refreshPromise)await refreshPromise;
    await refreshState();renderAll();
    showToast(stage==="Remove"?"Tracking entry removed.":stage==="Ignore"?"Dismissed from job search.":"Job saved.");
  }catch(e){$("jobError").textContent=e.message}finally{$("jobSave").disabled=false}
}
$("jobForm").onsubmit=e=>{e.preventDefault();saveJob($("jobStage").value)};
$("jobIgnore").onclick=()=>saveJob("Ignore");
$("jobRemove").onclick=()=>saveJob("Remove");
$("jobFilter").onchange=()=>renderMessages(true);
$("dueOnly").onclick=()=>{$("jobFilter").value=$("jobFilter").value==="Due"?"":"Due";renderMessages(true)};
$("quickJobs").onclick=openBoard;
$("trackJob").onclick=()=>{const m=getMessage(selectedId);if(m)showJob(m)};
const phoneMode=location.protocol==="https:"&&location.hostname.endsWith(".ts.net");
function pair(){
  for(const d of document.querySelectorAll("dialog[open]"))d.close();
  $("boardCards").replaceChildren();$("boardCards").signature=null;
  token="";recentDetails.clear();closeReader();Object.assign(state,{accounts:[],messages:[],jobs:{},demo:false});renderAll();
  try{localStorage.removeItem("harbor-pair")}catch(_){}
  if(!$("pairDialog").open)$("pairDialog").showModal();
}
if(phoneMode){
  document.body.classList.add("phone-mode");
  $("unpair").hidden=false;
  $("unpair").onclick=()=>{localStorage.removeItem("harbor-pair");location.reload()};
  $("pairDialog").oncancel=e=>e.preventDefault();
  $("pairForm").onsubmit=async e=>{
    e.preventDefault();token=$("pairKey").value.trim().toLowerCase();
    if(!/^[0-9a-f]{20}$/.test(token)){token="";$("pairError").textContent="Enter the 20 characters shown on your PC.";return}
    try{
      await api("/api/state");
      try{localStorage.setItem("harbor-pair",token)}catch(_){}
      $("pairKey").value="";$("pairDialog").close();await refreshState();
    }catch(_){token="";$("pairError").textContent="Check your key and confirm that your PC is online."}
  };
  try{token=localStorage.getItem("harbor-pair")||""}catch(_){token=""}
  if(!token)pair();
}


renderAll();
refreshState();
setInterval(refreshState,10000);
document.addEventListener("visibilitychange",()=>{if(document.visibilityState==="visible")refreshState()});
