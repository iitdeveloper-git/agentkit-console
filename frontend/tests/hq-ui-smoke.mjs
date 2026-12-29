import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { JSDOM, VirtualConsole } from "jsdom";

// Executes the actual production-built React bundle; all network calls are
// deterministic local in-memory fixtures. This tests interactions, not layout.
const dist = new URL("../../src/agentkit_console/static/dist/", import.meta.url);
const html = fs.readFileSync(new URL("index.html", dist), "utf8");
const bundlePath = html.match(/src="([^"]+\.js)"/)?.[1];
assert.ok(bundlePath);
const bundle = fs.readFileSync(new URL(`assets/${path.basename(bundlePath)}`, dist),"utf8");
const virtualConsole = new VirtualConsole();
const errors = [];
virtualConsole.on("jsdomError", (error) => errors.push(error.message));
const dom = new JSDOM(html, {
  url:"https://console.example.test/", runScripts:"outside-only", pretendToBeVisual:true, virtualConsole,
});
const w=dom.window, d=w.document;
const items=[], submissions=[];
const routed=process.env.HQ_UI_ROUTED==="1";
const specialists=["HQ / Operations","Marketing","Sales","Engineering Architect","Finance"].map((label,i)=>({
  id:String(i),label,configured:true,activity:"unknown",last_observed:null,task_id:null,
}));
const reply=(data)=>({ok:true,status:200,json:async()=>data});
w.fetch=async (input,init={})=>{
  const url=new URL(String(input),w.location.href);
  assert.equal(url.origin,w.location.origin,"Unexpected external request");
  const p=url.pathname;
  if (p==="/api/overview") return reply({overview:{first_pass_pct:null},repos:[{
    repo_id:"demo",display_name:"Demo",product_name:"Demo",profile:"standard",
  }],attention:[]});
  if (p==="/api/scorecard") return reply({scorecard:[]});
  if (p==="/api/tasks") return reply({tasks:[]});
  if (p==="/api/events") return reply({events:[]});
  if (p==="/api/mistakes") return reply({mistakes:[]});
  if (p==="/api/me") return reply({authenticated:true,user:{name:"Founder",email:"founder@example.test"},
    active_org:{org_id:"demo",name:"Demo",role:"admin"},orgs:[]});
  if (p==="/api/github/status") return reply({enabled:false,connected:false,installations:[]});
  if (p==="/api/hq") return reply({enabled:true,specialists,schedules:{source_status:"unavailable",source:"No authorized scheduler connector configured",items:[]}});
  if (p==="/api/hq/intake-options") return reply(routed ? {enabled:true,registration_mode:"agent",owners:["Developer"],sprints:[]} : {enabled:true,owners:["Developer"],sprints:[
    {id:"10",name:"Current sprint",state:"active"},{id:"20",name:"Future sprint",state:"future"},
  ]});
  if (p==="/api/inbox" && init.method==="POST"){
    const input=JSON.parse(init.body);submissions.push(input);
    assert.equal(input.placement,"current");assert.equal(input.sprint_id,routed?"":"10");assert.equal(input.owner,"Developer");
    assert.equal(input.internal_only,true);assert.match(input.request_id,/^[0-9a-f-]+$/i);
    const item={...input,inbox_id:"req_fixture",status:routed?"needs_info":"queued",created_at:"2026-12-29T12:00:00Z",
      updated_at:"2026-12-29T12:00:00Z",hq_registration:routed?{registration_mode:"agent",jira_key:"",task_id:"",placement:"current",sprint_id:"",registration_status:"pending",dispatch_allowed:false}:{jira_key:"DEMO-1",task_id:"T-01",
      placement:"current",sprint_id:"10",registration_status:"registered",dispatch_allowed:true}};
    items.push(item);return reply({status:"ok",item});
  }
  if (p==="/api/inbox") return reply({items});
  if (/\/api\/inbox\/[^/]+\/events/.test(p)) return reply({events:[]});
  throw new Error("Unexpected fixture path "+p);
};
w.AbortSignal.timeout ||= (ms)=>{const ctrl=new w.AbortController();w.setTimeout(()=>ctrl.abort(),ms);return ctrl.signal;};
const wait=async (predicate, description)=>{
  const until=Date.now()+5000;
  while(Date.now()<until){if(predicate()) return;await new Promise(r=>setTimeout(r,20));}
  throw new Error("Timed out: "+description+"\n"+d.body.textContent?.slice(0,2500));
};
const button=(text)=>Array.from(d.querySelectorAll("button")).find(b=>b.textContent.includes(text));
const setInput=(el,value)=>{
  const proto=el.tagName==="TEXTAREA"?w.HTMLTextAreaElement.prototype:w.HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(proto,"value").set.call(el,value);
  el.dispatchEvent(new w.Event("input",{bubbles:true}));
};
const choose=(el,value)=>{el.value=value;el.dispatchEvent(new w.Event("change",{bubbles:true}));};
w.eval(bundle);
try {
  await wait(()=>button("HQ & Schedules"),"HQ nav");
  button("HQ & Schedules").click();
  await wait(()=>d.body.textContent.includes("Company specialists"),"specialists view");
  assert.equal([...d.querySelectorAll(".agent-card")].length,5);
  assert.ok(d.body.textContent.includes("Schedule status unknown — no verified data"));
  button("New CEO Request").click();
  await wait(()=>d.body.textContent.includes("HQ PLACEMENT"),"HQ intake options");
  const modal=d.querySelector(".modal-card");
  assert.equal(modal.querySelectorAll("select").length,4);
  choose(modal.querySelectorAll("select")[2],"current");
  if(routed){
    await wait(()=>modal.textContent.includes("Receiving AI resolves the active Jira sprint"),"receiving agent sprint resolution");
    assert.equal(modal.querySelectorAll("select").length,4);
    choose(modal.querySelectorAll("select")[2],"future");
    await wait(()=>modal.textContent.includes("FUTURE JIRA SPRINT ID"),"future explicit input");
    choose(modal.querySelectorAll("select")[2],"current");
    await wait(()=>modal.textContent.includes("Receiving AI resolves the active Jira sprint"),"return current");
  }else{
    await wait(()=>modal.textContent.includes("JIRA SPRINT"),"current sprint selector");
    const sprint=modal.querySelectorAll("select")[3];
    assert.deepEqual([...sprint.options].map(o=>o.value),["","10"]);
    choose(sprint,"10");
  }
  setInput(modal.querySelector("input:not([type=checkbox])"),"UI synthetic task");
  setInput(modal.querySelector("textarea"),"Mock-only scope");
  await wait(()=>modal.querySelector("button[type=submit]").disabled===true,"internal work confirmation required");
  modal.querySelector("input[type=checkbox]").click();
  await wait(()=>!modal.querySelector("button[type=submit]").disabled,"authorized submit");
  modal.dispatchEvent(new w.Event("submit",{bubbles:true,cancelable:true}));
  await wait(()=>submissions.length===1,"intake POST");
  await wait(()=>!d.querySelector(".modal-card"),"modal closes after verified queue");
  button("Tasks & Inbox").click();
  await wait(()=>button("UI synthetic task"),"new inbox card");
  button("UI synthetic task").click();
  await wait(()=>d.body.textContent.includes(routed?"Receiving-agent evidence only":"Jira: DEMO-1 · Tasks: T-01"),"registration evidence drawer");
  if(routed) assert.ok(d.body.textContent.includes("Dispatch blocked or parked"));
  assert.equal(errors.length,0,errors.join("\n"));
  console.log("HQ built-UI interaction smoke PASS: specialists, scheduler unavailable, sprint and founder gate, registration payload and evidence drawer");
} finally {
  w.close();
}
