'use strict';

const byId = id => document.getElementById(id);
const app = byId('app');
const safe = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const blank = () => ({groups:[], flows:[], questions:[], notes:''});
const subjects = ['外部','项目管理机构','事业部（群）','地区分公司','公司','其他'];
const button = (act, label, style='', id='') => '<button type="button" class="btn '+style+'" data-act="'+act+'" data-id="'+safe(id)+'">'+safe(label)+'</button>';
const option = (id, text, selected) => '<option value="'+safe(id)+'"'+(id===selected?' selected':'')+'>'+safe(text)+'</option>';
const input = (name, value, required=false) => '<input name="'+name+'" value="'+safe(value)+'" maxlength="400"'+(required?' required':'')+'>';
const field = (text, html) => '<label>'+safe(text)+html+'</label>';
const open = value => value ? ' open' : '';
const makeId = () => crypto.randomUUID().replaceAll('-','').slice(0,18);
let session={}, projects=[], project=null, draft=null, revision=null, model=blank();
let flowId='', partId='', editor=null, proposal=null, previewAfter=true, requestChange=false;
let intake=true, versions=false, reviewForm='', showQuestions=false, showIssues=false, settings=false;
let selectedGroup='', busy=false, running=null, errors=[], issues=[], comparing=null, previewSequence=0, toastTimer;
let catalogs=[], uploadedCatalogs=[];
const omitted = new Set();
const current = () => model.flows.find(flow => flow.id===flowId);
const readOnly = () => Boolean(revision || draft?.status!=='editing');
const locked = () => Boolean(busy || running || proposal);
const projectPath = () => '/api/projects/'+project.project.id;
const draftPath = () => projectPath()+'/drafts/'+draft.id;

async function api(path, data) {
  const post = data!==undefined;
  const response = await fetch(path, post?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}:{});
  if (response.headers.get('Content-Type')?.includes('json')) {
    const result = await response.json();
    if (!response.ok) throw Object.assign(new Error(result.error || '操作失败。'),result);
    return result;
  }
  if (!response.ok) throw new Error('操作失败。');
  return response;
}
function notice(message, error=false) {
  const toast = byId('toast');
  clearTimeout(toastTimer);
  toast.textContent=message;
  toast.classList.toggle('error',error);
  toast.hidden=false;
  toastTimer=setTimeout(()=>toast.hidden=true,5500);
}
async function loadProject(id, draftId) {
  project=await api('/api/projects/'+id);
  const fallback=project.drafts.find(item=>item.status==='editing') || project.drafts[0];
  await loadDraft(project.drafts.some(item=>item.id===draftId)?draftId:fallback.id);
  selectedGroup=''; errors=[]; uploadedCatalogs=[]; omitted.clear();
}
async function loadDraft(id) {
  draft=await api(projectPath()+'/drafts/'+id);
  revision=null; model=draft.model; flowId=model.flows[0]?.id || '';
  intake=!model.flows.length; editor=null; comparing=null; partId=''; proposal=null; requestChange=false; reviewForm='';
  localStorage.setItem('folw-project',project.project.id);
}
async function refreshProjects() {
  projects=(await api('/api/projects')).projects;
}
async function createProject(name, demo=false) {
  const created=await api('/api/projects',{name,demo});
  await refreshProjects();
  await loadProject(created.id,created.draft);
}
async function save(next) {
  draft=await api(draftPath()+'/save',{etag:draft.etag,model:next});
  model=draft.model;
}
function storeNotes(next) {
  const notes=byId('notes')?.value || model.notes || '';
  return {...next,notes};
}
function intakeHtml() {
  const canEdit=!draft || !readOnly();
  if (!canEdit) return '';
  const stages=new Map();
  for(const g of model.groups) {
    const stage=g.phase||g.l1;
    if(!stages.has(stage))stages.set(stage,[]);
    stages.get(stage).push(g.name);
  }
  const scope=stages.size?'<details class="directory-summary"><summary>'+model.groups.length+
    ' 个工作模块</summary><dl>'+[...stages].map(([stage,names])=>'<dt>'+safe(stage)+'</dt><dd>'+safe(names.join('、'))+'</dd>').join('')+'</dl></details>':'';
  const catalogPicker=(list, id, empty)=>list.length?'<select id="'+id+'" aria-label="'+empty+'">'+option('',empty,'')+
    list.map((catalog,index)=>option(String(index),catalog.sheet==='业务目录'?catalog.name:catalog.sheet,'')).join('')+'</select>':'';
  const materials=(project?.materials || []).map(m=>'<label class="file"><input type="checkbox" data-material="'+safe(m.id)+'"'+
    (omitted.has(m.id)?'':' checked')+'><span>'+safe(m.name)+'</span></label>').join('');
  const choices=option('','全部工作模块',selectedGroup)+model.groups.map(g=>option(g.id,(g.phase?g.phase+' · ':'')+g.name,selectedGroup)).join('');
  return '<details id="intake" class="surface intake"'+open(intake)+'><summary'+(!model.flows.length?' hidden':'')+'>资料与说明</summary>'+
    '<div class="intake-fields"><div class="row">'+button('scope','导入业务目录')+
    catalogPicker(catalogs,'preset-catalog','选用运营参考')+
    '<a class="quiet" href="/api/scope-template">空白模板</a>'+
    (catalogs.length?'<a class="quiet" href="/api/scope-reference">下载运营参考</a>':'')+'</div>'+
    catalogPicker(uploadedCatalogs,'uploaded-catalog','选择表中的业务')+scope+
    '<div class="row">'+button('material','上传参考资料')+materials+'</div>'+
    field('补充说明（选填）','<textarea id="notes" rows="2" maxlength="16000">'+safe(model.notes)+'</textarea>')+
    '<div class="row end">'+(model.groups.length>1?'<select id="group-target" aria-label="生成范围">'+choices+'</select>':'')+
    button('generate','生成草稿','primary')+'</div></div></details>';
}
function projectHtml() {
  const choices=projects.map(p=>option(p.id,p.name,project?.project.id)).join('');
  return (choices?'<select id="project-select" aria-label="业务项目">'+choices+'</select>':'')+
    '<details id="settings"'+open(settings)+'><summary aria-label="项目操作">项目</summary><div class="menu">'+
    button('new-project','新建项目')+button('demo','打开示例')+
    (project?button('versions','版本与评审'):'')+'</div></details>';
}
function resultsHtml() {
  if (!model.flows.length) return '';
  const groups=model.groups.map(g=>{
    const list=model.flows.filter(f=>f.group===g.id);
    return list.length?'<optgroup label="'+safe(g.code+' '+g.name)+'">'+list.map(f=>option(f.id,f.code+' '+f.name,flowId)).join('')+'</optgroup>':'';
  }).join('');
  const others=model.flows.filter(f=>!model.groups.some(g=>g.id===f.group)).map(f=>option(f.id,f.name,flowId)).join('');
  const suggestions=requestChange || proposal;
  const visible=(proposal && previewAfter?proposal.model:model).flows.find(f=>f.id===flowId);
  const period=partId && visible?.parts.some(p=>p.id===partId)?partId:'';
  const parts=visible?.parts.length?'<label class="row quiet">视图<select id="part-select" aria-label="选择图页">'+
    option('','L3 全图',period)+visible.parts.map((p,i)=>option(p.id,'L4 '+(i+1)+' '+p.name,period)).join('')+'</select></label>':'';
  return '<section class="surface result" aria-label="流程草稿"><div class="row toolbar">'+
    '<select id="flow-select" aria-label="选择流程">'+groups+others+'</select><div class="row">'+
    (!readOnly() && !suggestions?button('change','按描述修改','quiet'):'')+
    '<details id="export"><summary>导出成果</summary><div class="menu">'+
    [['all','整套成果 ZIP'],['keyboard','键盘图 Excel'],['checklist','流程图清单 Excel'],['drawio','流程图 Draw.io']]
    .map(([kind,label])=>button('download',label,'',kind)).join('')+'</div></details></div></div>'+
    (suggestions?changeHtml():'')+
    '<div class="row graph-controls">'+parts+(readOnly()||proposal||editor?'':button('flow-info','流程信息','quiet'))+'</div>'+
    '<div class="review-layout'+(editor?' editing':'')+'"><div id="canvas" class="canvas" aria-label="泳道流程图"></div>'+
    (editor?editorHtml():'')+'</div><div id="handoffs"></div></section>';
}
function editorHtml() {
  const f=current();
  const step=f.steps.find(s=>s.id===editor.id);
  if (editor.type==='flow') {
    return '<form id="edit-flow" class="edit"><h2>流程信息</h2>'+
      field('流程名',input('name',f.name,true))+field('触发条件',input('trigger',f.trigger))+
      field('结束结果',input('result',f.result))+field('依据',input('source',f.source))+
      '<div class="row end">'+button('close-editor','取消')+'<button class="btn primary">保存</button></div></form>';
  }
  if (!step) return '';
  const choices=option('','按图中顺序',step.next)+option('@end','流程结束',step.next)+f.steps.filter(s=>s.id!==step.id).map(s=>option(s.id,s.name,step.next)).join('');
  const noChoices=option('','请选择',step.no)+option('@end','流程结束',step.no)+f.steps.filter(s=>s.id!==step.id).map(s=>option(s.id,s.name,step.no)).join('');
  const parts=f.parts.length?field('所属 L4','<select name="part">'+f.parts.map(p=>option(p.id,p.name,step.part)).join('')+'</select>'):'';
  return '<form id="edit-step" class="edit"><h2>编辑节点</h2>'+
    field('动作',input('name',step.name,true))+field('负责人',input('role',step.role))+
    field('所属主体','<select name="subject">'+option('','请选择',step.subject)+subjects.map(s=>option(s,s,step.subject)).join('')+'</select>')+
    field('产出',input('output',step.output))+
    '<details'+open(step.kind==='decision')+'><summary>节点设置</summary><div class="edit-more">'+
    field('类型','<select name="kind" id="step-kind">'+[['activity','动作'],['decision','判断'],['approval','审批']].map(([k,t])=>option(k,t,step.kind)).join('')+'</select>')+
    field('下一步 / 是','<select name="next">'+choices+'</select>')+
    '<div id="no-branch"'+(step.kind==='decision'?'':' hidden')+'>'+field('否','<select name="no">'+noChoices+'</select>')+'</div>'+
    parts+field('依据',input('reference',step.reference))+'</div></details>'+
    '<div class="row end">'+button('close-editor','取消')+'<button class="btn primary">保存</button></div></form>';
}
function changeHtml() {
  if (proposal) {
    return '<div class="proposal"><div class="row spread"><strong>修改预览</strong><div class="row">'+
      button('before','原稿',previewAfter?'quiet':'selected')+button('after','修改后',previewAfter?'selected':'quiet')+'</div></div>'+
      changeList(proposal.changes)+
      (proposal.issues.length?'<ul class="warnings">'+proposal.issues.map(i=>'<li>'+safe(i.message)+'</li>').join('')+'</ul>':'')+
      '<div class="row end">'+button('cancel-change','取消')+button('apply-change','应用修改','primary')+'</div></div>';
  }
  return '<form id="change-form" class="proposal">'+
    field('怎么改？','<textarea name="instruction" rows="2" required maxlength="4000"></textarea>')+
    '<details><summary>修改范围</summary><div class="range">'+model.flows.map(f=>
      '<label><input type="checkbox" name="target" value="'+safe(f.id)+'"'+(f.id===flowId?' checked':'')+'> '+safe(f.code+' '+f.name)+'</label>').join('')+'</div></details>'+
    '<div class="row end">'+button('cancel-change','取消')+'<button class="btn primary">预览修改</button></div></form>';
}
function changeList(changes) {
  return changes.length?'<ul class="changes">'+changes.map(c=>'<li><strong>'+safe(c.action+' '+c.name)+'</strong>'+
    (c.details.length?'<ul>'+c.details.map(d=>'<li>'+safe(d)+'</li>').join('')+'</ul>':'')+'</li>').join('')+'</ul>':'<p>暂无变更</p>';
}
function checkHtml() {
  if (!model.questions?.length && !issues.length && !errors.length) return '';
  const q=model.questions || [];
  return '<div id="checks">'+(errors.length?'<ul class="warnings">'+errors.map(error=>'<li>'+safe(error)+'</li>').join('')+'</ul>':'')+
    (q.length?'<details id="questions"'+open(showQuestions)+'><summary>'+q.length+' 项待核对</summary><ul>'+
    q.map((item,i)=>'<li class="row spread"><span>'+safe(item)+'</span>'+(!readOnly()?button('resolve','已核对','quiet',i):'')+'</li>').join('')+'</ul></details>':'')+
    (issues.length && (model.flows.length || showIssues)?'<details id="issues"'+open(showIssues)+'><summary>'+issues.length+' 项检查提示</summary><ul>'+
    issues.map(i=>'<li>'+safe(i.message)+'</li>').join('')+'</ul></details>':'')+'</div>';
}
function versionsHtml() {
  if (!project || !versions) return '';
  const action=draft?.status==='editing'?button('submit','提交评审'):
    draft?.status==='review'?button('return','退回修改')+button('merge','发布正式版','primary'):'';
  const names={submit:'提交评审',return:'退回修改',merge:'发布正式版'};
  return '<section class="surface secondary"><div class="row spread"><h2>版本与评审</h2>'+button('versions','关闭','quiet')+'</div>'+
    '<div class="row">'+project.drafts.map(d=>button('draft',d.name+' · '+({editing:'编制中',review:'待评审',merged:'已发布'}[d.status]),d.id===draft?.id&&!revision?'selected':'',d.id)).join('')+
    project.revisions.map(r=>button('revision','V'+r.version+'.0',r.version===revision?.version?'selected':'',r.version)).join('')+'</div>'+
    '<div class="row">'+(!revision?button('compare','对比变更','quiet')+action:'')+button('new-draft','新建修订稿','quiet')+'</div>'+
    (reviewForm?'<form id="review-form" data-action="'+reviewForm+'">'+field(reviewForm==='return'?'修改意见':'说明（选填）',
      '<input name="note" maxlength="800"'+(reviewForm==='return'?' required':'')+'>')+'<button class="btn primary">'+names[reviewForm]+'</button></form>':'')+
    (comparing?changeList(comparing):'')+'</section>';
}
function render() {
  byId('project-tools').innerHTML=session.user?projectHtml():'';
  if (!session.user) {
    app.innerHTML='<form id="login" class="surface secondary">'+field('你的称呼','<input name="name" required maxlength="60">')+
      (session.gated?field('邀请码','<input type="password" name="passcode" required>'):'')+'<button class="btn primary">进入工作台</button></form>';
    return;
  }
  app.innerHTML=(settings==='new'?'<form id="new-project" class="surface secondary">'+field('项目名称','<input name="name" maxlength="80" required>')+
    '<div class="row end">'+button('cancel-new','取消')+'<button class="btn primary">创建</button></div></form>':'')+
    intakeHtml()+(running?'<div class="progress row spread" role="status"><span>'+safe(running.label)+'</span>'+button('cancel-batch',running.stop?'收尾中…':'停止后续')+'</div>':'')+
    resultsHtml()+checkHtml()+versionsHtml();
  refreshPreview();
}
async function refreshPreview() {
  const canvas=byId('canvas');
  const sequence=++previewSequence;
  if (!canvas || !flowId) return;
  const source=proposal && previewAfter?proposal.model:model;
  const f=source.flows.find(f=>f.id===flowId);
  const part=f?.parts.some(p=>p.id===partId)?partId:'';
  try {
    const result=await api('/api/preview',{model:source,flow:flowId,part});
    if (sequence!==previewSequence || !canvas.isConnected) return;
    canvas.innerHTML=result.graph?diagram(result.graph):'';
    byId('handoffs').innerHTML=(result.graph?.handoffs || []).map(h=>'<p>'+safe(h.mark+' '+h.data+' · '+h.source+' → '+h.target)+'</p>').join('');
    if (!proposal) {
      issues=result.issues;
      const old=byId('checks');
      if(old)old.outerHTML=checkHtml();
      else if (checkHtml()) canvas.closest('.result').insertAdjacentHTML('afterend',checkHtml());
    }
  } catch(error) {
    if (canvas.isConnected) canvas.textContent=error.message;
  }
}
function diagram(g) {
  const esc=safe;
  const text=(x,y,value,cls='graph-label')=>'<text x="'+x+'" y="'+y+'" class="'+cls+'" text-anchor="middle">'+esc(value)+'</text>';
  const rect=(x,y,w,h,cls,rx=0)=>'<rect x="'+x+'" y="'+y+'" width="'+w+'" height="'+h+'" rx="'+rx+'" class="'+cls+'"/>';
  const rows=(value,size,n)=> {
    const letters=[...value], result=[];
    while(letters.length && result.length<n)result.push(letters.splice(0,size).join(''));
    if(letters.length)result[n-1]+='…';
    return result;
  };
  let svg='<svg width="'+g.width+'" height="'+g.height+'" viewBox="0 0 '+g.width+' '+g.height+'" aria-label="'+esc(g.title)+'">'+
    '<defs><marker id="arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0 0L8 4L0 8z"/></marker></defs>'+
    text(g.width/2,29,g.title);
  for(const lane of g.lanes) {
    svg+=rect(lane.x,lane.y,lane.w,lane.h,'lane')+rect(lane.x,lane.y,lane.w,48,'lane-head')+
      text(lane.x+lane.w/2,lane.y+19,lane.subject,'graph-small')+text(lane.x+lane.w/2,lane.y+37,lane.role);
  }
  for(const edge of g.edges) {
    const middle=edge.points[Math.floor(edge.points.length/2)], from=edge.points[0];
    svg+='<polyline points="'+edge.points.map(p=>p.join(',')).join(' ')+'" marker-end="url(#arrow)"/>'+
      (edge.label?text(from[0]+13,(from[1]+middle[1])/2,edge.label,'graph-small'):'');
  }
  for(const n of g.nodes) {
    const editing=n.step && !readOnly() && !proposal && !running;
    const cls='node '+n.kind+(editor?.id===n.id?' active':'');
    const x=n.x+n.w/2, y=n.y+n.h/2;
    const caption=(n.step?String(n.step).padStart(2,'0')+' ':'')+n.label;
    const lines=rows(caption,n.kind==='decision'?10:15,n.kind==='terminal'?1:2);
    svg+='<g'+(editing?' role="button" tabindex="0" aria-label="'+esc('编辑'+n.label)+'" data-act="edit" data-id="'+esc(n.id)+'"':'')+'><title>'+esc(n.label+(n.detail?' · '+n.detail:''))+'</title>';
    svg+=n.kind==='decision'?'<polygon points="'+[[x,n.y],[n.x+n.w,y],[x,n.y+n.h],[n.x,y]].map(p=>p.join(',')).join(' ')+'" class="'+cls+'"/>':
      rect(n.x,n.y,n.w,n.h,cls,n.kind==='terminal'?17:5);
    svg+=lines.map((line,j)=>text(x,y+4+(j-(lines.length-1)/2)*15-(n.detail?5:0),line)).join('')+
      (n.detail?text(x,n.y+n.h-5,rows(n.detail,16,1)[0],'graph-small'):'')+'</g>';
  }
  return svg+'</svg>';
}
function readFile(file) {
  if(file.size>11_000_000) throw new Error('单个文件请控制在 11 MB 以内。');
  return new Promise((resolve,reject)=>{
    const reader=new FileReader();
    reader.onload=()=>resolve(reader.result.split(',')[1]);
    reader.onerror=()=>reject(new Error('文件读取失败。'));
    reader.readAsDataURL(file);
  });
}
async function importScope(file) {
  const result=await api('/api/import-scope',{content:await readFile(file)});
  if(result.options.length>1) {
    uploadedCatalogs=result.options;
    render(); byId('uploaded-catalog').focus(); return;
  }
  await useCatalog(result.options[0]);
}
async function useCatalog(catalog) {
  const newBusiness=model.groups.length>0 && (model.groups.some(g=>g.phase)||catalog.groups.some(g=>g.phase)) &&
    model.groups[0].l1!==catalog.groups[0].l1;
  let preserved=storeNotes(model).notes;
  if (newBusiness || !project) {
    const name=catalog.name.slice(0,80);
    const existing=projects.find(p=>p.name===name);
    if(existing)await loadProject(existing.id);
    else await createProject(name);
    if(newBusiness)preserved=model.notes;
  }
  const exact=(a,b)=>a.name===b.name && a.phase===b.phase && a.l1===b.l1;
  const used=new Set();
  const groups=catalog.groups.map(g=>{
    const old=model.groups.find(p=>!used.has(p.id) && (exact(p,g) ||
      (!p.code_auto && !g.code_auto && p.code.toLowerCase()===g.code.toLowerCase() && (!p.phase || p.l1===g.l1))));
    if(old)used.add(old.id);
    const keepCode=old && (g.code_auto || model.flows.some(f=>f.group===old.id));
    return {...g,id:old?.id||makeId(),code:keepCode?old.code:(g.code_auto?'':g.code),code_auto:keepCode?old.code_auto:g.code_auto};
  });
  const reserved=new Set(groups.map(g=>g.code.toLowerCase()).filter(Boolean));
  if(reserved.size!==groups.filter(g=>g.code).length)throw new Error('原稿的模块编号与新目录冲突，请核对后重新导入。');
  let number=1;
  for(const g of groups.filter(g=>!g.code)) {
    while(reserved.has('g'+String(number).padStart(2,'0')))number++;
    g.code='G'+String(number++).padStart(2,'0');
    reserved.add(g.code.toLowerCase());
  }
  if (model.flows.some(f=>f.group && !groups.some(g=>g.id===f.group))) {
    throw new Error('新目录缺少已有流程所属的工作模块。请核对原表，或新建项目后导入。');
  }
  await save({...model,groups,notes:preserved});
  uploadedCatalogs=[]; selectedGroup=''; errors=[]; intake=true;
  render();
}
async function addMaterials(files) {
  const savedNotes=storeNotes(model).notes;
  if (!project) await createProject(files[0].name.replace(/\.[^.]+$/,'').slice(0,80));
  for (const file of files) {
    try { await api(projectPath()+'/materials',{name:file.name,content:await readFile(file)}); }
    catch(error) { notice(file.name+' · '+error.message,true); }
  }
  project=await api(projectPath());
  if (model.notes!==savedNotes) await save({...model,notes:savedNotes});
  render();
}
async function generate() {
  if (locked()) return;
  if (!model.groups.length) throw new Error('请先导入或选用业务目录。');
  if (!session.generation) throw new Error('生成服务尚未配置，请联系数字化部门。');
  const groups=selectedGroup?model.groups.filter(g=>g.id===selectedGroup):model.groups;
  const baseline=storeNotes(model);
  const ids=project.materials.filter(m=>!omitted.has(m.id)).map(m=>m.id);
  errors=[]; editor=null; intake=false;
  running={label:'准备起草',stop:false};
  let added=0;
  try {
    await save(baseline);
    for (const [index,group] of groups.entries()) {
      if(running.stop)break;
      running.label='起草 '+group.name+' · '+(index+1)+' / '+groups.length;
      render();
      let answer;
      try { answer=await api(projectPath()+'/generate',{model,group:group.id,notes:model.notes,materials:ids}); }
      catch (error) { errors.push(group.name+' · '+error.message);continue; }
      await save(answer.model);
      added+=answer.added.length;
      if(!flowId)flowId=answer.added[0]?.id || '';
      render();
    }
  } finally {
    const stopped=running.stop;
    running=null;
    if(!model.flows.length)intake=true;
    render();
    if(added || stopped)notice((stopped?'已停止后续生成，':'')+'已保存 '+added+' 张新流程草稿。');
  }
}
async function suggest(form) {
  const data=new FormData(form);
  const targets=data.getAll('target');
  if(!targets.length)throw new Error('请选择要修改的流程。');
  if(!session.generation)throw new Error('生成服务尚未配置，请联系数字化部门。');
  busy=true;
  form.querySelector('button[type=submit],button:not([type])').disabled=true;
  try {
    proposal=await api(projectPath()+'/suggest',{model:storeNotes(model),flows:targets,instruction:data.get('instruction')});
    previewAfter=true; editor=null; partId='';
    if(!targets.includes(flowId))flowId=targets[0];
    render();
  } finally {
    busy=false;
    const btn=form.querySelector('button[type=submit],button:not([type])');
    if(btn)btn.disabled=false;
  }
}
async function download(kind) {
  if(locked())return;
  const v=revision?.version || (draft.status==='merged'?draft.base+1:0);
  const path=v?projectPath()+'/published/export?version='+v+'&kind=':draftPath()+'/export?kind=';
  const result=await api(path+kind);
  const name=decodeURIComponent(result.headers.get('Content-Disposition')?.split("''").pop() || '流程成果');
  const url=URL.createObjectURL(await result.blob());
  const link=document.createElement('a');
  link.href=url; link.download=name; link.click();
  setTimeout(()=>URL.revokeObjectURL(url),15000);
  byId('export').open=false;
}
async function job(fn) {
  if(locked())return;
  busy=true;
  try { await fn(); }
  finally { busy=false; }
}
async function action(target) {
  const {act,id}=target.dataset;
  if(act==='cancel-batch' && running) { running.stop=true; target.textContent='收尾中…'; return; }
  if(act==='before' || act==='after') { previewAfter=act==='after'; render(); return; }
  if(act==='cancel-change') { proposal=null; requestChange=false; render(); return; }
  if(act==='apply-change' && proposal) {
    if(busy)return;
    const pending=proposal;
    proposal=null;
    try { await job(()=>save(pending.model)); }
    catch(error) { proposal=pending; throw error; }
    requestChange=false; render();return;
  }
  if(locked())return;
  switch(act) {
    case 'scope': byId('scope-file').click(); return;
    case 'material': byId('material-file').click(); return;
    case 'generate': return generate();
    case 'new-project': settings='new'; render(); byId('new-project').querySelector('input').focus(); return;
    case 'cancel-new': settings=false; render(); return;
    case 'demo': return job(async()=>{await createProject('通用示例',true);settings=false;render();});
    case 'edit': editor={type:'step',id}; render(); byId('edit-step').querySelector('input').focus(); return;
    case 'flow-info': editor={type:'flow'}; render(); return;
    case 'close-editor': editor=null; render(); return;
    case 'change': requestChange=true; editor=null; render(); byId('change-form').querySelector('textarea').focus(); return;
    case 'download': return download(id);
    case 'resolve': return job(async()=>{await save({...storeNotes(model),questions:model.questions.filter((_,i)=>i!==Number(id))});render();});
    case 'versions': versions=!versions; settings=false; render(); return;
    case 'compare': comparing=(await api(draftPath()+'/compare')).changes; render(); return;
    case 'draft': await loadDraft(id); render(); return;
    case 'revision':
      revision=await api(projectPath()+'/published?version='+id);
      model=revision.model; flowId=model.flows[0]?.id || ''; partId=''; editor=null; render(); return;
    case 'new-draft': return job(async()=>{
      const next=await api(projectPath()+'/drafts',{name:'修订稿 '+(project.drafts.length+1)});
      project=await api(projectPath()); await loadDraft(next.id); render();
    });
    case 'submit': case 'merge': case 'return': reviewForm=act; render(); return;
  }
}
function report(error) {
  notice(error.message,true);
  if(error.issues){issues=error.issues;showIssues=true;render();}
}
document.addEventListener('click',event=>{
  const target=event.target.closest('[data-act]');
  if(target)action(target).catch(report);
});
document.addEventListener('keydown',event=>{
  if(![' ','Enter'].includes(event.key) || !event.target.matches('svg [data-act]'))return;
  event.preventDefault();action(event.target).catch(report);
});
document.addEventListener('toggle',event=>{
  const node=event.target;
  if(!node.isConnected)return;
  if(node.id==='intake')intake=node.open;
  if(node.id==='settings' && settings!=='new')settings=node.open;
  if(node.id==='questions')showQuestions=node.open;
  if(node.id==='issues')showIssues=node.open;
},true);
document.addEventListener('input',event=>{
  if(event.target.id==='notes')model.notes=event.target.value;
});
document.addEventListener('change',async event=>{
  const el=event.target;
  try {
    if(el.id==='flow-select') {
      flowId=el.value;partId='';editor=null;
      if (byId('change-form'))refreshPreview();
      else render();
    } else if(el.id==='part-select') {partId=el.value;refreshPreview();}
    else if(el.id==='step-kind')byId('no-branch').hidden=el.value!=='decision';
    else if(el.id==='group-target')selectedGroup=el.value;
    else if((el.id==='uploaded-catalog'||el.id==='preset-catalog') && el.value!=='') {
      const choice=(el.id==='preset-catalog'?catalogs:uploadedCatalogs)[Number(el.value)];
      el.value='';
      await job(()=>useCatalog(choice));
    }
    else if(el.dataset.material)el.checked?omitted.delete(el.dataset.material):omitted.add(el.dataset.material);
    else if(el.id==='scope-file' && el.files.length) {
      const [file]=el.files;el.value='';await job(()=>importScope(file));
    } else if(el.id==='material-file' && el.files.length) {
      const files=[...el.files];el.value='';await job(()=>addMaterials(files));
    } else if(el.id==='project-select') {
      if(locked()) {el.value=project.project.id; return;}
      await job(async()=>{await loadProject(el.value);render();});
    }
  } catch(error) { report(error); }
});
document.addEventListener('submit',async event=>{
  event.preventDefault();
  const form=event.target;
  if(locked())return;
  const data=new FormData(form);
  try {
    if(form.id==='login') {
      session=await api('/api/session',Object.fromEntries(data));
      await boot();
    } else if(form.id==='new-project') await job(async()=>{
      await createProject(data.get('name').trim());settings=false;render();
    });
    else if(form.id==='edit-step'||form.id==='edit-flow') await job(async()=>{
      const fields=Object.fromEntries(data);
      if(!fields.name.trim())throw new Error('请填写名称。');
      const value=structuredClone(storeNotes(model));
      const flow=value.flows.find(f=>f.id===flowId);
      if(form.id==='edit-step') {
        if (fields.kind!=='decision')fields.no='';
        Object.assign(flow.steps.find(s=>s.id===editor.id),fields);
      } else Object.assign(flow,fields);
      await save(value);editor=null;render();notice('已保存');
    });
    else if(form.id==='change-form')await suggest(form);
    else if(form.id==='review-form') await job(async()=>{
      const act=form.dataset.action;
      draft=await api(draftPath()+'/'+act,{etag:draft.etag,note:data.get('note'),model:storeNotes(model)});
      model=draft.model; project=await api(projectPath()); reviewForm='';render();notice('已更新版本');
    });
  } catch(error) { report(error); }
});
async function boot() {
  if(session.user) {
    await refreshProjects();
    try { catalogs=(await api('/api/catalogs')).options; }
    catch(error) { notice('运营参考暂不可用。'+error.message,true); }
    const id=localStorage.getItem('folw-project');
    if(projects.length)await loadProject(projects.some(p=>p.id===id)?id:projects[0].id);
  }
  render();
}
api('/api/session').then(async data=>{session=data;await boot();}).catch(report);
