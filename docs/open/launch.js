"use strict";
function destination(value){
  const match=/^(?:https:\/\/)?([a-z0-9-]+\.[a-z0-9-]+\.ts\.net)(?::8443)?\/?$/i.exec(value.trim());
  return match?"https://"+match[1].toLowerCase()+":8443/":"";
}
if(typeof module!=="undefined")module.exports=destination;
else document.getElementById("launcher").onsubmit=e=>{
  e.preventDefault();
  const url=destination(document.getElementById("address").value);
  if(url)location.assign(url);
  else document.getElementById("error").textContent="Use just the private .ts.net address from your PC, without a key or extra path.";
};
