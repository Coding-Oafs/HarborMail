/* Deterministic, local-only smart views. No external services or mailbox writes. */
(function(root) {
  "use strict";
  const labels = {focus:"Priority inbox", action:"Action needed", receipts:"Receipts & orders", newsletters:"Newsletters", attachments:"With attachments"};
  const isSmart = key => Object.prototype.hasOwnProperty.call(labels,key);
  function classify(m) {
    const subject=String(m.subject||"").toLowerCase();
    const snippet=String(m.snippet||"").toLowerCase();
    const sender=String(m.sender_email||"").toLowerCase();
    const automated=/\b(?:no[._-]?reply|do[._-]?not[._-]?reply|notifications?|newsletter|updates?|marketing|orders?|receipts?|mailer-daemon)@/.test(sender);
    const receipt=/\b(?:receipt|invoice|order (?:confirmation|placed|shipped|delivered|number)|shipping confirmation|payment (?:received|confirmation|successful)|purchase confirmation|your (?:order|bill))\b/.test(subject);
    const newsletter=!!m.bulk||/\b(?:newsletter|digest|weekly roundup|unsubscribe|mailing list|special offer|sale ends|% off)\b/.test(subject+" "+snippet)||/\b(?:newsletter|marketing|promo|news)@/.test(sender);
    const explicitAction=/\b(?:action required|response required|reply required|urgent|asap|overdue|deadline|due (?:today|tomorrow|by)|please (?:reply|respond|confirm|review|sign|complete|approve|verify)|needs? (?:your|a) (?:response|approval|signature|attention)|payment due)\b/.test(subject+" "+snippet);
    const request=!automated&&!newsletter&&!receipt&&(/\b(?:could|can|would) you\b|\blet me know\b|\bare you (?:free|available)\b/.test(snippet)||/\?\s*$/.test(subject));
    const action=explicitAction&&(!newsletter||!!m.important)||request;
    const focus=!!(m.starred||m.important||action||(!m.read&&!automated&&!newsletter&&!receipt));
    const score=(m.starred?12:0)+(m.important?10:0)+(action?8:0)+(!m.read?4:0)+(!automated&&!newsletter&&!receipt?2:0)+(m.has_attachments?1:0)-(newsletter&&!action?5:0)-(receipt&&!action?2:0);
    return {focus,action,receipt,newsletter,score};
  }
  function matches(m,key) {
    if(m.folder!=="inbox")return false;
    const c=classify(m);
    return key==="focus"?c.focus:key==="action"?c.action:key==="receipts"?c.receipt:key==="newsletters"?c.newsletter&&!c.receipt:key==="attachments"?!!m.has_attachments:false;
  }
  function badge(m) {
    const c=classify(m);
    if(c.action)return {label:"Action needed",kind:"action"};
    if(m.important||m.starred)return {label:"Priority",kind:"priority"};
    if(c.receipt)return {label:"Receipt / order",kind:"receipt"};
    if(c.newsletter)return {label:"Newsletter",kind:"newsletter"};
    return null;
  }
  function compare(a,b,order) {
    const dates=(Date.parse(b.date)||0)-(Date.parse(a.date)||0);
    return order==="priority"?classify(b).score-classify(a).score||dates:order==="oldest"?-dates:dates;
  }
  const api={labels,isSmart,classify,matches,badge,compare};
  if(typeof module!=="undefined"&&module.exports)module.exports=api;
  else root.HarborSmart=api;
})(typeof globalThis!=="undefined"?globalThis:this);
