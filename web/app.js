const $=id=>document.getElementById(id);
function add(parent,tag,text="",cls=""){
  const e=document.createElement(tag); e.textContent=text;e.className=cls;parent.append(e);return e
}
function button(parent,text,handler,cls=""){
  const b=add(parent,"button",text,cls);b.type="button";b.onclick=handler;return b
}
const input=document.querySelector("textarea"),chat=$("chat"),trace=$("trace");
const demo="FIFO，两个空框，访问 1 2 1 3。前三步缺页、缺页、命中，最后淘汰了 2，我哪里错了？";
const compare="对比 FIFO 和 LRU，3 个页框，访问 1 2 3 4 1 2 5 1 2 3 4 5";
let tid=localStorage.getItem("hai-thread"),busy=false, retry=null;
async function api(url,data){
  const res=await fetch("/api/threads"+url,data?{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)}:{});
  if(res.status===404 && !data && tid){localStorage.removeItem("hai-thread");tid=null;return init()}
  if(!res.ok){const err=await res.json();throw Error(typeof err.detail==="string"?err.detail:"请求失败")}
  return res.json()
}
function draw(run,index,err){
  const box=add(trace,"div");
  function paint(i){
    box.replaceChildren();
    const nav=add(box,"div","","nav");
    add(nav,"b",run.policy+" · "+run.frames+" 框 · "+run.faults+" 次缺页");
    button(nav,"←",()=>paint(i-1)).disabled=i===0;
    button(nav,"→",()=>paint(i+1)).disabled=i===run.trace.length-1;
    const grid=add(box,"div","","grid"),labels=add(grid,"div","","col");
    ["访问",...run.trace[0].slots.map((_,j)=>"框 "+(j+1)),"结果"].forEach(x=>add(labels,"div",x));
    run.trace.forEach((r,j)=>{
      const c=add(grid,"div","","col"+(i===j?" selected":"")+(err===j+1?" err":""));
      c.onclick=()=>paint(j);c.style.cursor="pointer";
      add(c,"div",r.page,"head");
      r.slots.forEach(x=>add(c,"div",x??"–"));
      add(c,"div",r.fault?"缺":"中",r.fault?"miss":"hit")
    });
    const r=run.trace[i];
    const line=add(box,"div","","explain");
    add(line,"b","第 "+r.step+" 步　"+(r.fault?"缺页":"命中")+(r.evicted!==null?"，淘汰页 "+r.evicted:"")+(err===r.step?" · 与作答不一致":""));
    add(line,"div","淘汰优先级　"+r.eviction_order.join(" → "),"hint");
    const selected=grid.querySelector(".selected");
    trace.scrollLeft=selected.offsetLeft-grid.offsetLeft-trace.clientWidth/2
  }
  paint(index)
}
const cpuDemo="比较 FCFS 和 SJF，进程为 P1(0,6) P2(1,4) P3(2,1)，分别给出平均等待时间。";
function drawCPU(run){
  const panel=add(trace,"div","","cpu");
  add(panel,"b",run.policy+" · 平均等待 "+run.mean_wait.toFixed(2)+" · 平均周转 "+run.mean_turnaround.toFixed(2));
  const chart=add(panel,"div","","gantt");
  for(const row of run.spans){
    const el=add(chart,"div",row.name??"空闲",row.name?"job":"idle");
    el.style.flexGrow=String(row.end-row.start);
    add(el,"div",row.start+"–"+row.end);
  }
  const table=add(panel,"table");
  const header=add(table,"tr");
  for(const name of ["进程","到达","运行","开始","结束","等待","周转"])add(header,"th",name);
  for(const job of run.rows){
    const tr=add(table,"tr");
    for(const key of ["name","arrival","burst","start","end","wait","turnaround"])add(tr,"td",job[key]);
  }
}
function show(r,card){
  document.querySelectorAll("article").forEach(e=>e.classList.remove("active"));card?.classList.add("active");
  for(const el of [trace,$("events"),$("notes")])el.replaceChildren();
  if(!r?.runs.length){
    const e=add(trace,"div","","empty");
    if(!r)add(e,"b","1 → 2 → 1 → 3");
    add(e,"p",r?"本轮没有模拟记录。可回放之前的计算。":"运行左侧示例，逐步查看页框变化与淘汰顺序。","hint")
  }
  r?.runs.forEach((run,j)=>run.kind==="cpu"?drawCPU(run):draw(run,(j===0&&r.error_step||run.trace.length)-1,j===0?r.error_step:null));
  if(r){
    r.events.forEach((s,i)=>add($("events"),"span",(i+1)+" "+s));
    add($("events"),"div",(r.mode==="model"?"模型选路":r.mode==="direct"?"直接批改":"离线规则")+" · "+r.elapsed_ms+" ms"+(r.model_calls?" · "+r.model_calls+" 次模型调用 · "+((r.prompt_tokens||0)+(r.completion_tokens||0))+" tokens":""),"hint");
    for(const t of r.tools||[]){
      const d=add($("events"),"details");
      add(d,"summary",t.name+" · "+t.elapsed_ms+" ms");
      add(d,"pre",JSON.stringify(t.args,null,2));
    }
  }else add($("events"),"p","等待第一个任务","hint");
  if(!r?.sources.length)add($("notes"),"p","暂无引用。可以问我 FIFO 或 LRU 的规则。","hint");
  r?.sources.forEach(n=>{const d=add($("notes"),"details");add(d,"summary","操作系统 / "+n.title+(n.id?" · "+n.id:""));add(d,"p",n.text);if(n.source)add(d,"div",n.source+"  L"+n.line+" · "+n.mode+" · BM25 "+n.bm25+" · cosine "+n.cosine,"hint")});
}
function render(r){
  add(chat,"article",r.message,"user");
  const card=add(chat,"article",r.answer);
  button(card,"回放本轮 ↗",()=>{show(r,card);if(innerWidth<=860)trace.scrollIntoView()});
  $("score").textContent="练习答对 "+r.correct+" / "+r.attempts;
  show(r,card);chat.scrollTop=chat.scrollHeight
}
async function init(){
  if(!tid){tid=(await api("",{})).id;localStorage.setItem("hai-thread",tid)}
  const h=await api("/"+tid);if(!h)return;
  $("mode").textContent=h.mode==="model"?(h.model||"模型工具模式"):"离线规则模式";
  chat.replaceChildren();show(null);
  if(!h.turns.length){
    const w=add(chat,"div","","welcome");
    add(w,"b","从一道题开始");
    button(w,"01　帮我找出 FIFO 作答中的错误 ↗",()=>send(demo));
    button(w,"02　同一序列，对比两种算法 ↗",()=>send(compare));
    button(w,"03　CPU 调度实验 · FCFS 与 SJF ↗",()=>send(cpuDemo));
    button(w,"04　出一道变式题考考我 ↗",()=>send("出一道题考我"))
  }
  h.turns.forEach(render)
}
async function send(value){
  const message=value.trim();if(busy||!message||!tid)return;
  busy=true;$("send").disabled=true;$("reset").disabled=true;input.value="";
  if(retry?.message!==message)retry={message,request_id:crypto.randomUUID()};
  const loading=add(chat,"article","正在处理…");chat.scrollTop=chat.scrollHeight;
  try{
    const r=await api("/"+tid+"/turns",retry);
    retry=null;loading.remove();chat.querySelector(".welcome")?.remove();render(r)
  }catch(e){loading.textContent=e.message;input.value=message}
  finally{busy=false;$("send").disabled=false;$("reset").disabled=false}
}
for(const [name,q] of [["示例纠错",demo],["算法对比",compare],["CPU 调度",cpuDemo],["查依据","讲义依据在哪？"],["考考我","换一道题考我"]])
  button($("actions"),name,()=>send(q));
$("reset").onclick=()=>{localStorage.removeItem("hai-thread");location.reload()};
document.querySelector("form").onsubmit=e=>{e.preventDefault();send(input.value)};
input.onkeydown=e=>{if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing){e.preventDefault();send(input.value)}};
init().catch(()=>add(chat,"p","无法恢复会话，请点击新会话。"))
const drawer=$("drawer"),content=$("content");
function openPanel(title){
  content.replaceChildren();$("heading").textContent=title;
  if(!drawer.open)drawer.showModal()
}
$("close").onclick=()=>drawer.close();
$("library").onclick=()=>{
  openPanel("课程知识库");
  const f=add(content,"form"),q=add(f,"input");
  q.placeholder="查概念，例如快表与缺页";
  const go=add(f,"button","搜索");
  const list=add(content,"div");
  f.onsubmit=async e=>{
    e.preventDefault();list.replaceChildren();go.disabled=true;
    list.textContent="正在检索…";
    try{
      const res=await fetch("/api/knowledge?q="+encodeURIComponent(q.value));
      if(!res.ok)throw Error();
      const data=await res.json();list.replaceChildren();
      add(list,"p",(data.mode==="hybrid"?"BGE-M3 + BM25 · RRF":"BM25")+"　"+data.docs.length+" 条","hint");
      for(const d of data.docs){
        const box=add(list,"article");add(box,"b",d.title);
        add(box,"p",d.text);add(box,"div",d.source+"  L"+d.line+" · "+d.id,"hint")
      }
    }catch{list.textContent="检索失败，请检查本地模型和课程文件。"}
    finally{go.disabled=false}
  };
  f.requestSubmit()
};
async function memoryPanel(filter="open"){
  openPanel("错题与学习记忆");
  const info=await (await fetch("/api/memory")).json();
  add(content,"p",info.focus?"优先复习 "+info.focus+" · 新会话也会沿用":"暂无待复习的薄弱点");
  add(content,"p",info.stats.map(s=>s.policy+" 答对 "+s.correct+"/"+s.count).join("　")||"完成练习后可查看累计成绩","hint");
  const controls=add(content,"div","","controls");
  for(const [status,name] of [["open","待复习"],["done","变式已通过"]])
    button(controls,name+" "+info.items.filter(x=>x.status===status).length,()=>memoryPanel(status),status===filter?"primary":"");
  for(const item of info.items.filter(x=>x.status===filter)){
    const d=item.task,card=add(content,"article");
    add(card,"b",d.policy+" / "+d.frames+" 框　"+(d.step?"第 "+d.step+" 步":"缺页总数")+"有误");
    add(card,"p","访问 "+d.refs.join(" → "));
    const detail=add(card,"details");add(detail,"summary","核对作答");
    if(d.submitted.prefix)add(detail,"p","你的判断　"+d.submitted.prefix.map(x=>x?"缺":"中").join(" "));
    if(d.submitted.victim!=null)add(detail,"p","你最后淘汰了 "+d.submitted.victim);
    if(d.submitted.faults!=null)add(detail,"p","你计算的缺页数 "+d.submitted.faults);
    if(d.correction)add(detail,"p","第 "+d.step+" 步应为"+(d.correction.fault?"缺页":"命中")+(d.correction.evicted!=null?"，淘汰 "+d.correction.evicted:""));
    add(detail,"p","正确总缺页数 "+d.expected);
    add(card,"p","答错 "+item.failures+" 次 · 变式复习 "+item.reviews+" 次","hint");
    const row=add(card,"div","","controls");
    button(row,"练一道变式题",async()=>{
      if(busy)return;
      busy=true;
      try{
        const r=await api("/"+tid+"/review/"+item.id,{});
        drawer.close();chat.querySelector(".welcome")?.remove();render(r);input.focus()
      }catch(e){alert(e.message)}finally{busy=false}
    },"primary");
    button(row,"移除",async()=>{
      if(!confirm("移除此条错题？累计成绩保留。"))return;
      await fetch("/api/memory/"+item.id,{method:"DELETE"});memoryPanel(filter)
    })
  }
  add(content,"p","按同一浏览器的学习标识保存。通过一道同算法变式题仅表示本次复习通过。","hint");
  button(content,"清空本学习档案及全部对话",async()=>{
    if(!confirm("将删除本学习标识的全部课程、资料、会话、成绩和错题，无法恢复。确认清空？"))return;
    const res=await fetch("/api/memory",{method:"DELETE"});
    if(res.ok){localStorage.removeItem("hai-thread");location.reload()}
  },"danger")
}
$("mistakes").onclick=()=>memoryPanel();
