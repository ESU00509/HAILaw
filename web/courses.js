const $=id=>document.getElementById(id),body=$("body"),hero=$("hero");
const warn="开启后，相关资料片段、问题和简答作答可能发送至配置的模型服务并产生费用。请仅使用有权处理的资料。";
const tabs=["资料","知识点","复习计划","答疑","练习与错题","模拟考试"];
let catalog,course,tab=0,selected="",editing=false,pending=false;
function el(parent,tag,text="",cls=""){
  const node=document.createElement(tag);node.textContent=text;node.className=cls;parent.append(node);return node;
}
function btn(p,text,fn,cls="ghost"){
  const b=el(p,"button",text,cls);b.type="button";b.onclick=fn;return b;
}
function line(p,cls="line"){return el(p,"div","",cls)}
function card(p=body){return el(p,"article")}
function tag(p,text,cls=""){return el(p,"span",text,"tag "+cls)}
async function api(path="",method="GET",data){
  const opts={method};
  if(data instanceof FormData)opts.body=data;
  else if(data){opts.body=JSON.stringify(data);opts.headers={"Content-Type":"application/json"}}
  const res=await fetch("/api/courses"+path,opts);
  if(!res.ok){
    let msg=await res.json().catch(()=>({}));
    throw Error(typeof msg.detail==="string"?msg.detail:"操作失败，请检查输入或重新加载课程。")
  }
  return res.json()
}
async function busy(job,text="正在处理…"){
  if(pending)return;
  pending=true;document.body.classList.add("pending");document.querySelector(".shell").inert=true;$("busy").hidden=false;$("busy").textContent=text;
  try{await job()}catch(e){alert(e.message)}
  finally{document.body.classList.remove("pending");document.querySelector(".shell").inert=false;$("busy").hidden=true;pending=false}
}
async function load(id){
  catalog=await api();
  const valid=catalog.courses.find(c=>c.id===id)||catalog.courses[0];
  course=valid?await api("/"+valid.id):null;
  if(course)localStorage.setItem("hai-course",course.id);
  tab=0;selected="";render();
}
function act(op,args={},after=()=>{}){
  return busy(async()=>{
    course=await api("/"+course.id+"/action","POST",{op,...args});after();render()
  },({ask:"正在检索课程资料…",exam:"正在编排试卷…",submit:"正在批改…",practice:"正在准备练习…"})[op])
}
function go(n){tab=n;selected="";render()}
function openSettings(edit=false){
  editing=edit;
  $("name").disabled=edit;$("name").value=edit?course.name:"";
  $("settings").querySelector("h2").textContent=edit?"调整复习安排":"新建课程";
  const next=new Date(catalog.today+"T12:00:00Z");next.setUTCDate(next.getUTCDate()+13);
  $("exam").min=catalog.today;$("exam").value=edit?course.exam_date:next.toISOString().slice(0,10);
  $("minutes").value=edit?course.minutes:45;$("opt").style.display=!edit&&catalog.online?"":"none";
  $("enable").checked=false;
  $("notice").textContent=edit?"将从今天起重新排期，并重置计划打卡。":catalog.online?warn:"当前为本地模式。可整理原文、查资料、生成填空题并自动核对答案。";
  $("modal").showModal()
}
$("create").onclick=()=>openSettings();$("cancel").onclick=()=>$("modal").close();
$("settings").onsubmit=e=>{
  e.preventDefault();$("modal").close();
  const args={exam_date:$("exam").value,minutes:Number($("minutes").value)};
  if(editing)return act("reschedule",args);
  busy(async()=>{const d=await api("","POST",{...args,name:$("name").value,ai:$("enable").checked});await load(d.id)})
};
function cite(parent,id){
  const p=course.parts.find(x=>x.id===id);
  if(!p)return;
  btn(parent,p.source+" · "+p.loc,()=>{
    $("excerpt").textContent=p.source+" · "+p.loc+(p.ocr?" · OCR":"")+"\n\n"+p.text;
    $("source").showModal()
  })
}
function render(){
  for(const name of ["list","stats","hero","tabs","body"])$(name).replaceChildren();
  for(const c of catalog.courses)btn($("list"),c.name,()=>busy(()=>load(c.id)),course?.id===c.id?"active":"");
  if(!course){
    const box=line(hero,"lead");
    el(box,"small","HAI  /  STUDY");
    el(box,"h1","从一份课件，开始一门课的复习");
    el(box,"p","把课件、教材和往年试卷放在一起。找出重点，按考试日期安排学习，用一份模拟卷检查掌握情况。");
    btn(box,"＋ 创建第一门课",()=>openSettings(),"");
    const grid=line(body,"grid");
    for(const [n,t,p] of [["01","整理资料","查看每个要点的原文和出处，按页核对识别结果。"],["02","安排复习","按日期学习，围绕薄弱点练习，让错题按时回来。"],["03","模拟考试","提交后逐题核对答案、评分依据和知识来源。"]]){
      const b=card(grid);tag(b,n);el(b,"h3",t);el(b,"p",p)
    }return;
  }
  const due=course.errors.filter(e=>!e.mastered&&e.due<=course.today).length;
  el(hero,"small",course.ai?"AI  /  模型辅助":"LOCAL  /  本地处理");
  el(hero,"h1",course.name);
  el(hero,"p","考试 "+course.exam_date+"　每天 "+course.minutes+" 分钟　待复习 "+due+" 题");
  const r=line(hero,"actions");
  btn(r,"查看计划",()=>go(2),"");btn(r,"问课程问题",()=>go(3));btn(r,"调整日期",()=>openSettings(true));
  if(course.model_available||course.ai)btn(r,course.ai?"关闭模型辅助":"开启模型辅助",()=>{
    if(course.ai||confirm(warn))act("ai")
  });
  tabs.forEach((t,i)=>btn($("tabs"),t,()=>go(i),tab===i?"active":""));
  for(const [t,n] of [["资料",course.docs.length],["知识片段",course.parts.length],["完成计划",course.done.length+" / "+course.plan.length],["待巩固错题",course.errors.filter(e=>!e.mastered).length]]){
    const row=line($("stats"),"metric");el(row,"span",t);el(row,"b",n)
  }
  if(tab&&!course.parts.length){
    const b=card();el(b,"h3","请先导入这门课的资料");btn(b,"去上传",()=>go(0));return
  }
  [materials,outline,plan,qa,()=>papers(false),()=>papers(true)][tab]()
}
function materials(){
  const box=card();el(box,"h2","导入资料");
  el(box,"p","课件支持 PPT / PPTX，教材与试卷可上传 PDF、DOCX、JPG、PNG、TXT 或 Markdown。每份 ≤ 32 MB，扫描版 PDF 每份最多识别 35 页。");
  const row=line(box,"actions"),kind=el(row,"select");
  ["课件","教材","试卷","笔记"].forEach(t=>el(kind,"option",t));
  const file=el(row,"input");file.type="file";file.multiple=true;file.accept=".pdf,.ppt,.pptx,.docx,.txt,.md,.jpg,.jpeg,.png";
  btn(row,"上传并整理",()=>busy(async()=>{
    if(!file.files.length)throw Error("请先选择资料");
    const errors=[];
    for(const f of [...file.files]){
      $("busy").textContent="正在解析 "+f.name+" …";
      try{
        if(f.size>33554432)throw Error("超过 32 MB");
        const data=new FormData();data.append("file",f);data.append("kind",kind.value);
        course=await api("/"+course.id+"/upload","POST",data)
      }catch(e){errors.push(f.name+"："+e.message)}
    }
    render();if(errors.length)alert(errors.join("\n"))
  }),"");
  el(box,"p",course.ai?warn:"提取的正文保存在本机数据库，不保留原文件。扫描件识别可能有误，请核对公式和图表。");
  for(const doc of course.docs){
    const b=card(),r=line(b);tag(r,doc.kind);
    btn(r,"删除资料",()=>{
      if(confirm("将删除资料、关联错题，并清空本课所有答疑、试卷及打卡记录。确认删除？"))act("remove",{target:doc.id})
    },"danger");
    el(b,"h3",doc.name);el(b,"p","已读 "+doc.pages+" 页或段落组　OCR "+doc.ocr+" 页　模型提炼 "+course.parts.filter(p=>p.doc===doc.id&&p.ai).length+" 段");
    if(doc.skipped.length)el(b,"p","未读到文字："+doc.skipped.join("、"),"warn");
    btn(b,"查看知识点",()=>go(1))
  }
  btn(body,"删除整门课",()=>{if(confirm("永久删除这门课的全部资料与学习记录？"))busy(async()=>{for(const p of course.papers)sessionStorage.removeItem("draft-"+course.id+"-"+p.id);await api("/"+course.id,"DELETE");await load()})},"danger")
}
function outline(){
  const row=line(body),q=el(row,"input");q.placeholder="搜索知识点或原文";
  if(course.ai)btn(row,"重新提炼代表片段",()=>act("study"));
  const grid=line(body,"grid");
  function filter(){
    grid.replaceChildren();let limit=0;
    for(const p of course.parts){
      if(!(p.title+p.text+p.summary).toLowerCase().includes(q.value.toLowerCase()))continue;
      if(++limit>80)break;
      const b=card(grid);tag(b,p.ai?"模型摘要":p.kind+" · 原文");el(b,"h3",p.title);el(b,"p",p.summary);
      const r=line(b,"actions");cite(r,p.id);
      btn(r,"针对练习",()=>generate("practice",1,p.id),"")
    }
    if(!limit)el(grid,"p","未找到匹配内容");
    if(limit>80)el(grid,"p","仅展示前 80 项，请缩小搜索范围。")
  }
  q.oninput=filter;filter()
}
function plan(){
  const top=card();el(top,"h2","每日复习安排");el(top,"p","先学试卷涉及的知识点和易错内容，再做自测。错题在次日、通过后第 3 天和第 7 天安排复习。");
  const bar=el(top,"progress");bar.max=course.plan.length;bar.value=course.done.length;
  const parts=new Map(course.parts.map(p=>[p.id,p]));
  for(const day of course.plan){
    const b=card(),r=line(b);el(r,"b",day.date+"　"+day.goal+" · "+day.minutes+" 分钟");
    btn(r,day.done?"✓ 已完成":"打卡",()=>act("toggle",{target:day.date}),day.done?"":"ghost");
    el(b,"p",day.allocation);
    if(day.due.length)btn(b,"复习 "+day.due.length+" 道错题",()=>go(4));
    const a=line(b,"actions");
    for(const id of day.topics){
      const p=parts.get(id);btn(a,p.title,()=>{ $("excerpt").textContent=p.source+" · "+p.loc+"\n\n"+p.text;$("source").showModal()})
    }

    if(day.date===course.exam_date)btn(a,"去模拟考试",()=>go(5),"");
    else if(day.topics.length)btn(a,"随堂练习",()=>generate("practice",1,day.topics[0]),"")
  }
}
function qa(){
  const b=card();el(b,"h2","基于本课资料提问");el(b,"p",course.ai?"回答中的片段标识可在下方核对。":"当前为本地模式，展示匹配原文。启用模型辅助后可生成讲解。");
  const q=el(b,"textarea");q.placeholder="输入问题，例如：为什么需要数据库索引？";q.maxLength=1500;
  btn(b,"提问",()=>act("ask",{text:q.value}),"");
  for(const record of [...course.chat].reverse()){
    const a=card();tag(a,record.mode);el(a,"h3",record.question);el(a,"p",record.answer);
    const r=line(a,"actions");record.sources.forEach(id=>cite(r,id))
  }
}
function generate(op,count,target=""){
  act(op,{count,target},()=>{tab=op==="exam"?5:4;selected=course.papers[0].id})
}
function errors(){
  const panel=card();el(panel,"h2","错题复习");
  if(!course.errors.length)el(panel,"p","交卷后答错的题目会出现在这里。");
  for(const e of [...course.errors].sort((a,b)=>a.due.localeCompare(b.due))){
    const row=el(panel,"details");
    el(row,"summary",(e.mastered?"已巩固":e.due<=course.today?"今天复习":e.due+" 复习")+" · "+e.stem.slice(0,46));
    el(row,"p",e.stem+"\n上次作答："+(e.last||"未作答")+"\n参考答案："+e.answer+"\n"+e.explain);
    el(row,"p","答错 "+e.failures+" 次　连续通过 "+e.streak+" 次");
    btn(row,"复习此考点",()=>generate("review",1,e.id));cite(row,e.source)
  }
}
function papers(exam){
  const b=card(),r=line(b);
  el(r,"h2",exam?"模拟考试":"课程自测");
  const a=line(r,"actions"),num=el(a,"input");num.type="number";num.min=1;num.max=15;num.value=exam?10:3;
  btn(a,exam?"生成模拟卷":"生成练习",()=>generate(exam?"exam":"practice",Number(num.value)),"");
  el(b,"p",course.ai?"按资料尝试生成单选、填空和简答题。资料不足时使用原文填空补充。":"本地按原文出填空题。模型辅助支持单选、填空和简答。");
  el(b,"p","每题 1 分，最多 15 题，题量以实际生成数为准。");
  const list=course.papers.filter(p=>(p.kind==="exam")===exam);
  if(!list.length){if(!exam)errors();return}
  const p=list.find(x=>x.id===selected)||list[0];
  const paper=card(),head=line(paper),pick=el(head,"select");
  paper.classList.add("printable");
  list.forEach((v,i)=>{const o=el(pick,"option",v.day+" · "+(list.length-i)+" · "+(v.submitted?"已批改":"待作答")+" · "+v.questions.length+" 题");o.value=v.id});
  pick.value=p.id;pick.onchange=()=>{selected=pick.value;render()};
  if(exam)btn(head,"打印试卷",()=>window.print());
  if(p.submitted){
    const assessed=p.questions.filter(x=>x.points!==null);
    el(paper,"h2","得分 "+assessed.reduce((sum,x)=>sum+x.points,0)+" / "+assessed.length+"　待核对 "+(p.questions.length-assessed.length)+" 题");
    el(paper,"p","模型评分仅供参考，点击来源对照教材。")
  }
  const reads=[];
  const draft="draft-"+course.id+"-"+p.id;
  const saved=JSON.parse(sessionStorage.getItem(draft)||"[]");
  if(p.submitted)sessionStorage.removeItem(draft);
  p.questions.forEach((q,i)=>{
    const row=el(paper,"div","","question");tag(row,(i+1)+" · "+q.kind+" · "+q.origin);el(row,"h3",q.stem);
    if(p.submitted){
      tag(row,q.points===null?"待核对":q.points+" 分",q.points===1?"":"warn");
      if(q.options.length)el(row,"p",q.options.join(" / "));
      el(row,"p","你的作答："+(q.submitted||"未作答")+"\n参考答案："+q.answer+"\n"+q.feedback+"\n"+q.explain);
      cite(row,q.source);
      if(q.points===null)for(const correct of [true,false])btn(row,correct?"我答对了":"加入错题",()=>act("manual",{target:p.id,index:i,correct}))
    }else if(q.options.length){
      for(const opt of q.options){const l=el(row,"label"),c=el(l,"input");c.type="radio";c.name="q"+i;c.value=opt;c.checked=saved[i]===opt;l.append(opt)}
      reads.push(()=>row.querySelector(":checked")?.value||"")
    }else{
      const t=el(row,"textarea");t.placeholder="输入答案";t.maxLength=3000;t.value=saved[i]||"";reads.push(()=>t.value)
    }
  });
  paper.oninput=()=>{if(!p.submitted)sessionStorage.setItem(draft,JSON.stringify(reads.map(f=>f())))};
  if(!p.submitted)btn(paper,"提交批改",()=>{
    const answers=reads.map(f=>f().trim());if(answers.some(x=>!x)&&!confirm("有题目未作答，确认提交？"))return;
    act("submit",{target:p.id,answers},()=>selected=p.id)
  },"");
  if(!exam)errors()
}
busy(()=>load(localStorage.getItem("hai-course")),"正在载入课程…")
