"use strict";
const Jobs=(()=>{
 function suggest(m){
  const s=m.subject||"",t=s+" "+(m.snippet||"");
  if(/\b(job alerts?|recommended jobs|jobs you may|new jobs|job matches|jobs for you)\b/i.test(s))return "";
  if(/\b(interview invitation|interview request|interview confirmation|phone screen|screening call|schedule (?:an |your )?interview|onsite interview|next round|interview availability)\b/i.test(t))return "Interview";
  if(/\b(job offer|offer of employment|offer letter|employment offer)\b/i.test(t))return "Offer";
  if(/\b(other candidates|not moving forward|not selected|decided not to proceed)\b/i.test(t)&&/application|position|candidate|hiring/i.test(t))return "Closed";
  if(/\b(your application (?:for|to|has|was|at)|application (?:received|confirmation|status|update)|thank you for applying|received your application|job application|application submitted)\b/i.test(t))return "Applied";
  if(/\b(recruiter|recruiting|talent acquisition|hiring manager|job opportunity|career opportunity|open position)\b/i.test(t+" "+m.sender+" "+m.sender_email))return "Recruiter";
  return "";
 }
 function today(d=new Date()){return [d.getFullYear(),String(d.getMonth()+1).padStart(2,"0"),String(d.getDate()).padStart(2,"0")].join("-")}
 function due(j){return !!j?.due&&j.due<=today()&&!["Closed","Ignore"].includes(j.stage)}
 function list(state,account="",filter=""){
  const records=new Map(state.messages.map(m=>[m.id,m])),jobs=state.jobs||{};
  for(const [id,j] of Object.entries(jobs))if(!records.has(id))records.set(id,{...j.summary,missing:true});
  return [...records.values()].filter(m=>{
    const j=jobs[m.id],stage=j?.stage||suggest(m);
    if(account&&m.account_id!==account||!stage||(!j&&m.folder==="trash"))return false;
    if(filter==="Ignored")return stage==="Ignore";
    if(stage==="Ignore")return false;
    if(filter==="Due")return due(j);
    if(filter==="Tracked")return !!j;
    if(filter==="Suggested")return !j;
    return !filter||stage===filter;
  });
 }
 return {suggest,today,due,list};
})();
if(typeof module!=="undefined")module.exports=Jobs;
