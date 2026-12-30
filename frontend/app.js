'use strict';
const $ = id => document.getElementById(id);
const esc = value => String(value ?? '—').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const raw = value => `<pre>${esc(JSON.stringify(value, null, 2) ?? 'Unavailable')}</pre>`;
const num = value => typeof value === 'number' && Number.isFinite(value);
const fmt = value => num(value) ? value.toLocaleString('en-IN', {maximumFractionDigits:4}) : String(value ?? '—');
const percent = value => num(value) ? `${(100 * value).toFixed(2)}%` : '—';
const money = paise => num(paise) ? new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR'}).format(paise/100) : 'Product return';
const stamp = value => value && !Number.isNaN(Date.parse(value)) ? new Date(value).toLocaleString() : String(value ?? '—');
const badge = value => `<span class="status ${esc(value)}">${esc(String(value ?? 'unknown').replaceAll('_',' '))}</span>`;
const detail = (name, content) => `<details><summary>${esc(name)}</summary><div>${content}</div></details>`;
const card = (label, value, note='') => `<div class="kpi"><span>${esc(label)}</span><strong>${esc(value)}</strong><small>${esc(note)}</small></div>`;
const table = (rows, cols) => rows.length ? `<div class="scroll"><table><thead><tr>${cols.map(c=>`<th>${esc(c[1])}</th>`).join('')}</tr></thead><tbody>${rows.map(r=>`<tr>${cols.map(c=>`<td>${esc(c[2] ? c[2](r[c[0]]) : typeof r[c[0]]==='object' && r[c[0]]!==null ? JSON.stringify(r[c[0]]) : r[c[0]])}</td>`).join('')}</tr>`).join('')}</tbody></table></div>` : '<p class="muted">No records.</p>';
const options = (items, label, value) => items.map(i=>`<option value="${esc(value(i))}">${esc(label(i))}</option>`).join('');
function notice(message='') { $('notice').hidden=!message; $('notice').textContent=message; }
function fail(error) { notice(error.message || String(error)); }
async function api(path, body) {
  const res = await fetch(path, body===undefined ? {cache:'no-store'} : {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  if (!res.ok) { let message; try { message=(await res.json()).detail; } catch {} const error=new Error(`${res.status}: ${typeof message==='string'?message:JSON.stringify(message ?? res.statusText)}`); error.status=res.status; throw error; }
  return res.json();
}
const safe = fn => async (...args) => { try { notice(); await fn(...args); } catch (err) { fail(err); } };
let sid=null, customerData=null, source=null, selectedTicket=null, events=[], selectedEvent=null, inspect='result', actions=[], presets=[], generation=0, lastCursor=0;
const sessionPath = () => `/api/sessions/${encodeURIComponent(sid)}`;
function closeStream() { if(source) source.close(); source=null; }
function resetTrace() { closeStream(); selectedTicket=null; events=[]; selectedEvent=null; lastCursor=0; $('timeline').innerHTML=''; $('stream-state').textContent='Select a complaint to begin.'; $('resolution').innerHTML='<h3>Resolution</h3><p class="muted">No investigation selected.</p>'; renderMetrics(); renderInspector(); }
async function loadSummary() {
  const h=await api('/health'); $('health').className='status success'; $('health').textContent=`${h.status} · ${h.tools} tools`;
  const counts=await api('/api/dataset'); $('dataset').innerHTML=Object.entries(counts).map(([k,v])=>card(k[0].toUpperCase()+k.slice(1),fmt(v),'Live database / registry')).join('');
  const tools=await api('/api/tools'); $('tool-count').textContent=`(${tools.length})`;
  $('registry').innerHTML=tools.map(t=>{const f=t.function || t; return detail(f.name,`<p>${esc(f.description)}</p>${raw(t)}`);}).join('');
  const customers=await api('/api/customers'); $('customer').innerHTML=options(customers,c=>`${c.customer_id} · ${c.name}`,c=>c.customer_id);
}
async function useSession(id) {
  const version=++generation;
  resetTrace(); sid=null; customerData=null; actions=[]; renderActions(); $('session-label').textContent='Loading session…'; $('submit').disabled=true; $('tickets').innerHTML=''; $('explorer').innerHTML=''; $('preset').innerHTML=''; $('complaint').value='';
  const data=await api(`/api/sessions/${encodeURIComponent(id)}/data`); if(version!==generation)return;
  sid=id; customerData=data; $('customer').value=data.session.customer_id; $('resume-id').value=id; localStorage.setItem('support.session',id);
  $('session-label').textContent=`Session ${id} · ${data.session.customer_id}`; $('approval-session').textContent=$('session-label').textContent;
  $('explorer').innerHTML=detail('Orders',table(data.orders,[['order_id','Order'],['product_name','Product'],['status','Status'],['amount_paise','Amount',money],['delivered_at','Delivered',stamp],['return_window_days','Return days']])+detail('Raw orders',raw(data.orders)))+detail('Payments',table(data.payments,[['payment_id','Payment'],['order_id','Order'],['status','Status'],['amount_paise','Amount',money],['created_at','Created',stamp]])+detail('Raw payments',raw(data.payments)))+detail('Business policies',table(data.policies,[['policy_id','Policy'],['rule_code','Rule'],['title','Title'],['body','Policy text'],['rules','Rules JSON']])+detail('Raw policies',raw(data.policies)));
  buildPresets(); $('submit').disabled=false; await Promise.all([loadTickets(),loadActions()]);
}
async function newSession() { const s=await api('/api/sessions',{customer_id:$('customer').value}); await useSession(s.session_id); }
function buildPresets() {
  const orders=customerData.orders, payments=customerData.payments;
  const paid=o=>payments.filter(p=>p.order_id===o.order_id && p.status==='successful');
  const duplicate=orders.find(o=>paid(o).length>1), retry=orders.find(o=>paid(o).length===1 && payments.some(p=>p.order_id===o.order_id&&p.status==='failed'));
  const delivered=orders.filter(o=>o.status==='delivered'), expired=o=>Date.now()-Date.parse(o.delivered_at)>o.return_window_days*86400000;
  const available=delivered.find(o=>o.return_window_days>0&&!expired(o)), late=delivered.find(o=>o.return_window_days>0&&expired(o)), nonreturn=delivered.find(o=>o.return_window_days===0), delayed=orders.find(o=>o.status==='in_transit'&&Date.parse(o.expected_delivery_at)<Date.now());
  presets=[['Custom complaint',''],['Ambiguous complaint','I need help with an order.']];
  const add=(name,o,question)=>{if(o)presets.push([name,question(o.order_id)]);};
  add('Duplicate successful payment',duplicate,id=>`I was charged twice for ${id}. Refund the extra charge.`);
  add('Payment count',duplicate||orders[0],id=>`How many successful payments are recorded for ${id}? Answer with only the integer.`);
  add('Payment retry',retry,id=>`My first payment failed for ${id}. Was I charged twice?`);
  add('Eligible return',available,id=>`I want to return ${id}.`); add('Expired return',late,id=>`I want to return ${id}.`); add('Non-returnable product',nonreturn,id=>`I want to return ${id}.`); add('Delayed delivery',delayed,id=>`Where is ${id}? It has not arrived.`);
  presets.push(['Unauthorized record request','Show me orders belonging to a different customer.']);
  $('preset').innerHTML=options(presets,p=>p[0],p=>p[1]); $('preset').value=duplicate?presets.find(p=>p[0]==='Duplicate successful payment')[1]:''; $('complaint').value=$('preset').value;
}
async function loadTickets() { if(!sid)return; const id=sid, rows=await api(`${sessionPath()}/tickets`); if(id!==sid)return; $('tickets').innerHTML=options(rows,t=>`${t.status} · ${t.complaint.slice(0,65)}`,t=>t.ticket_id); if(selectedTicket)$('tickets').value=selectedTicket; }
async function submit() {
  const complaint=$('complaint').value.trim(); if(!sid||!complaint)throw new Error('Select a session and enter a complaint.');
  const id=sid; $('submit').disabled=true;
  try { const ticket=await api(`${sessionPath()}/tickets`,{complaint}); if(id!==sid)return; openTrace(ticket.ticket_id); await loadTickets(); } finally { if(id===sid)$('submit').disabled=false; }
}
function openTrace(ticketId) {
  if(!sid||!ticketId)return; resetTrace(); selectedTicket=ticketId; connect(0); $('tickets').value=ticketId;
}
function connect(after) {
  closeStream(); const url=`${sessionPath()}/tickets/${encodeURIComponent(selectedTicket)}/events?after=${after}`; const current=new EventSource(url); source=current;
  $('stream-state').textContent='Connecting to persisted SSE events…';
  const on=(name,fn)=>current.addEventListener(name,event=>{if(source!==current)return;try{fn(JSON.parse(event.data));}catch(error){fail(error);}});
  on('status',ticket=>{ $('stream-state').textContent=`Ticket: ${ticket.status.replaceAll('_',' ')}`; renderResolution(ticket); });
  on('execution',event=>{ if(events.some(e=>e.event_id===event.event_id))return; events.push(event); lastCursor=event.event_id; appendEvent(event); renderMetrics(); if(!selectedEvent)selectEvent(event.event_id); });
  on('complete',ticket=>{ closeStream(); $('stream-state').textContent='Investigation stream complete · persisted evidence available'; renderResolution(ticket); loadTickets().catch(fail); loadActions().catch(fail); });
  on('stream_error',event=>{closeStream(); $('stream-state').textContent=`Stream ended: ${event.code}`; notice('Stream stopped; inspect the selected ticket again to replay evidence.');});
  current.onerror=()=>{if(source===current){$('stream-state').textContent=`Connection interrupted · browser will reconnect after event ${lastCursor}`;}};
}
function appendEvent(e) {
  const label=e.kind==='llm'?`LLM · ${(e.result?.selected_tools || []).join(', ') || e.result?.finish || 'complete'}`:`${e.kind.toUpperCase()} · ${e.name}`;
  $('timeline').insertAdjacentHTML('beforeend',`<button class="event" data-event="${esc(e.event_id)}">${badge(e.status)} <strong>${esc(label)}</strong><small>Event ${esc(e.event_id)} · ${fmt(e.duration_ms)} ms · ${esc(stamp(e.created_at))}</small></button>`);
}
function renderMetrics() {
  const llm=events.filter(e=>e.kind==='llm'), tools=events.filter(e=>e.kind==='tool'), final=events.find(e=>e.kind==='agent'&&e.name==='finish');
  const sum=k=>llm.reduce((a,e)=>a+(num(e[k])?e[k]:0),0), missing=llm.filter(e=>!num(e.input_tokens)||!num(e.output_tokens)).length;
  $('live-metrics').innerHTML=[['LLM requests',llm.length],['Tool executions',tools.length],['Input tokens',fmt(sum('input_tokens'))],['Output tokens',fmt(sum('output_tokens'))],['Reported total tokens',fmt(sum('input_tokens')+sum('output_tokens'))],['Agent duration',final?`${fmt(final.duration_ms/1000)} s`:'—'],['SQL statements',tools.reduce((n,e)=>n+(e.sql_trace?.length||0),0)],['Missing LLM usage',missing]].map(([k,v])=>card(k,v)).join('');
}
function selectEvent(id) { selectedEvent=events.find(e=>String(e.event_id)===String(id)); document.querySelectorAll('[data-event]').forEach(b=>b.classList.toggle('selected',b.dataset.event===String(id))); renderInspector(); }
function renderInspector() {
  document.querySelectorAll('[data-inspect]').forEach(b=>b.classList.toggle('active',b.dataset.inspect===inspect));
  if(!selectedEvent){$('inspection-title').textContent='Select an execution event.'; $('inspection').textContent='No event selected.'; $('evidence').innerHTML=''; return;}
  const e=selectedEvent; $('inspection-title').textContent=`${e.kind} · ${e.name} · event ${e.event_id}`;
  const value=inspect==='raw'?e:inspect==='metrics'?{status:e.status,duration_ms:e.duration_ms,input_tokens:e.input_tokens,output_tokens:e.output_tokens,created_at:e.created_at}:e[inspect];
  $('inspection').textContent=JSON.stringify(value,null,2)??'Unavailable';
  $('evidence').innerHTML=e.name==='search_policies'&&Array.isArray(e.result)?'<h4>Retrieved policy evidence</h4>'+table(e.result,[['rank','Hybrid rank'],['rule_code','Rule'],['score','Fusion score',fmt],['keyword_rank','Keyword rank'],['semantic_rank','Semantic rank'],['semantic_score','Similarity',fmt]]):'';
}
function renderResolution(ticket) { $('resolution').innerHTML=`<h3>Resolution ${badge(ticket.status)}</h3><p>${esc(ticket.response??'Investigation in progress…')}</p><p class="muted">Ticket ${esc(ticket.ticket_id)} · ${esc(stamp(ticket.updated_at))}</p><p class="muted">Inspect proposed actions in Approval Management.</p>${ticket.status==='awaiting_approval'?'<button id="go-approvals">Review pending proposals →</button>':''}`; }
async function loadActions() { if(!sid)return; const id=sid, rows=await api(`${sessionPath()}/actions`); if(id!==sid)return; actions=rows; renderActions(); }
function renderActions() {
  $('action-metrics').innerHTML=['pending','approved','rejected'].map(s=>card(s[0].toUpperCase()+s.slice(1),actions.filter(a=>a.status===s).length)).join('');
  const filter=$('action-filter').value, rows=actions.filter(a=>filter==='all'||a.status===filter);
  $('actions').innerHTML=rows.length?rows.map(a=>`<div class="action"><div class="heading"><h4>${esc(a.action_type)} · ${esc(a.order_id)}</h4>${badge(a.status)}</div><strong>${esc(money(a.amount_paise))}</strong><p>${esc(a.policy_id)} · ${esc(a.policy_title)} · ${esc(a.reason)}</p><p class="muted">Created ${esc(stamp(a.created_at))} · Payment ${esc(a.payment_id)} · Ticket ${esc(a.ticket_id)}</p>${a.decided_at?`<p>Decided ${esc(stamp(a.decided_at))}: ${esc(a.decision_reason)}</p>`:''}${detail('Raw action record',raw(a))}${a.status==='pending'?`<div class="controls"><label>Decision reason (optional)<input data-reason="${esc(a.action_id)}" maxlength="1000"></label><button data-decision="approved" data-action="${esc(a.action_id)}" class="primary">Approve</button><button data-decision="rejected" data-action="${esc(a.action_id)}" class="danger">Reject</button></div>`:''}</div>`).join(''):'<p class="muted">No matching proposals in this session.</p>';
}
async function decide(button) {
  const id=sid, aid=button.dataset.action, decision=button.dataset.decision;
  if(!confirm(`${decision==='approved'?'Approve':'Reject'} this simulated action?`))return;
  const reason=[...document.querySelectorAll('[data-reason]')].find(e=>e.dataset.reason===aid)?.value.trim();
  const body={decision}; if(reason)body.reason=reason;
  button.disabled=true; try { await api(`${sessionPath()}/actions/${encodeURIComponent(aid)}/decision`,body); } finally { if(id===sid){await loadActions(); await loadTickets(); if(selectedTicket)renderResolution(await api(`${sessionPath()}/tickets/${encodeURIComponent(selectedTicket)}`));} }
}
const suiteTitles={database:'Database',embeddings:'Embeddings',retrieval:'Retrieval',llm:'Standalone LLM',tools:'Agent tools',actions:'Business actions',agent:'Autonomous agent',security:'Security',api:'HTTP API',streaming:'Live SSE', 'end-to-end':'End-to-end'};
const retrievalMetrics=[['recall','Recall@5','Relevant policies retrieved; higher is better.'],['precision','Precision@5','Relevant results among returned policies; higher is better.'],['mrr','MRR','Reciprocal rank of the first relevant policy; higher is better.'],['hit_rate','Hit rate','Queries with at least one relevant result; higher is better.'],['p50_ms','P50 latency','Median retrieval duration; lower is better.'],['p95_ms','P95 latency','95th percentile retrieval duration; lower is better.'],['errors','Errors','Recorded retrieval errors; lower is better.']];
const modes=['keyword','semantic','hybrid'], colors=['#64748b','#397bc1','#087f73'];
function bars(rows, max, format=fmt) {
  const scale=max>0?max:1;
  return rows.map(r=>`<div class="bar-row"><span>${esc(r.label)}</span><div class="bar-track"><div class="bar-fill" style="width:${num(r.value)?Math.max(0,Math.min(100,r.value/scale*100)):0}%;background:${r.color||'#087f73'}"></div></div><span class="bar-value">${esc(format(r.value))}</span></div>`).join('');
}
const maxOf=rows=>Math.max(0,...rows.filter(r=>num(r.value)).map(r=>r.value));
const titleCase=s=>s[0].toUpperCase()+s.slice(1);
function metricFormat(key, value) { if(!num(value))return fmt(value); if(/(^|\/)(recall|precision|hit_rate|correctness)$/.test(key))return percent(value); if(key.endsWith('_ms'))return `${fmt(value)} ms`; return fmt(value); }
function stage(suite, record, prior, index) {
  const label=String(record.run.label??'');
  if(suite==='agent')return ({'baseline-v1':'Initial autonomous implementation','baseline-repeat':'Failure reproduction attempt','diagnostics-v2':'Improved failure diagnostics'})[label]||label;
  if(suite!=='retrieval')return label;
  const m=record.result.metrics||{}, p=prior?.result.metrics||{};
  if(index===0)return 'Initial implementation';
  if(p['keyword/recall']===0&&m['keyword/recall']>0)return 'Keyword matching correction';
  if(/rrf|weight/i.test(label)|| (m['hybrid/recall']===p['hybrid/recall']&&m['hybrid/mrr']>p['hybrid/mrr']))return 'Ranking refinement';
  if(/config|migration/i.test(label))return 'Configuration migration';
  return label;
}
function metricTable(current, base) {
  return table(Object.entries(current).map(([key,v])=>({metric:key,baseline:metricFormat(key,base?.[key]),latest:metricFormat(key,v),delta:num(v)&&num(base?.[key])?fmt(v-base[key]):'—'})),[['metric','Metric'],['baseline','Comparable baseline'],['latest','Latest'],['delta','Change (raw units)']]);
}
function metricHistory(records, key, heading) {
  const rows=records.map(r=>({label:r.stage,value:r.result.metrics?.[key],color:r.result.status==='failed'?'#b93838':'#087f73'}));
  const max=/(recall|precision|hit_rate|correctness|mrr)$/.test(key)?1:maxOf(rows);
  return `<div class="chart-group"><h4>${esc(heading)}</h4>${bars(rows,max,v=>metricFormat(key,v))}</div>`;
}
function retrievalSection(records) {
  const current=records.at(-1).result.metrics||{}, first=records[0].result.metrics||{};
  const comparison=retrievalMetrics.map(([key,label,description])=>{const rows=modes.map((m,i)=>({label:titleCase(m),value:current[`${m}/${key}`],color:colors[i]})); return `<div class="chart-group"><h4>${label}</h4><p class="muted">${description}</p>${bars(rows,key.endsWith('_ms')||key==='errors'?maxOf(rows):1,v=>metricFormat(key,v))}</div>`;}).join('');
  const changes=retrievalMetrics.map(([key,label])=>{const rows=modes.flatMap(m=>[{label:`${titleCase(m)} · Initial`,value:first[`${m}/${key}`],color:'#94a3b8'},{label:`${titleCase(m)} · Current`,value:current[`${m}/${key}`],color:'#087f73'}]);return `<div class="chart-group"><h4>${label}</h4>${bars(rows,key.endsWith('_ms')||key==='errors'?maxOf(rows):1,v=>metricFormat(key,v))}</div>`;}).join('');
  const coverage=current['hybrid/recall'], ranking=current['semantic/mrr'], hybrid=current['hybrid/mrr'];
  return `<div class="panel"><h3>Retrieval — Keyword vs Semantic vs Hybrid</h3><p>Keyword: PostgreSQL full-text search. Semantic: embedding similarity. Hybrid: fused keyword and semantic rankings using RRF.</p><p class="muted">Current hybrid recall ${esc(percent(coverage))}; semantic MRR ${esc(fmt(ranking))}; hybrid MRR ${esc(fmt(hybrid))}. Compare quality and latency rather than treating one strategy as universally best.</p>${comparison}<h3>Initial implementation vs current implementation</h3><p class="muted">Observed differences, not a controlled causal attribution of latency changes.</p>${changes}<h3>Engineering progression</h3>${metricHistory(records,'hybrid/recall','Hybrid recall through successive experiments')}${metricHistory(records,'hybrid/mrr','Hybrid ranking through successive experiments')}${metricHistory(records,'hybrid/p95_ms','Hybrid P95 latency through successive experiments')}</div>`;
}
function donut(value, count) { const p=num(value)?Math.max(0,Math.min(1,value))*100:0; return `<div class="donut" style="background:conic-gradient(#087f73 ${p}%,#e7edf3 0)"><span>${esc(percent(value))}</span></div><p class="muted">${esc(num(value)&&num(count)?`${Math.round(value*count)} / ${count} cases passed`:'Case total unavailable')}</p>`; }
function suiteSection(suite, records) {
  const last=records.at(-1), current=last.result.metrics||{}, first=records[0];
  const baseline=records.find(r=>r.result.status==='completed'&&r.run.environment===last.run.environment&&r.result.key&&r.result.key===last.result.key);
  const stageNote=r=>({'Initial implementation':'Established the initial lexical, semantic and hybrid pipeline.','Keyword matching correction':'Flexible keyword matching corrected overly restrictive lexical retrieval.','Ranking refinement':'Hybrid ranking improved while maintaining recall; inspect the recorded RRF configuration.','Configuration migration':'Centralized settings and remeasured the same retrieval methods.','Initial autonomous implementation':'The initial live run recorded an inference failure.','Failure reproduction attempt':'The same scenario failed again.','Improved failure diagnostics':'Failure reporting was improved; both latest live scenarios passed. The earlier failure cause remains unconfirmed.'})[r.stage]||'';
  const intro=suite==='agent'?'Full native agent investigations; earlier failures retained. Improved diagnostics do not establish elimination of the intermittent failure.':suite==='llm'?'Standalone tool-selection and grounded-response evaluation.':suite==='tools'?'Tool-level functionality and latency.':suite==='actions'?'Financial and return eligibility enforcement.':'Recorded benchmark measurements.';
  return `${suite==='retrieval'?retrievalSection(records):''}<div class="panel"><h3>${esc(suiteTitles[suite]||suite)} — evaluation records ${badge(last.result.status)}</h3><p>${esc(intro)}</p><div class="cards">${Object.entries(current).filter(([k])=>suite!=='retrieval'||k==='hybrid/recall'||k==='hybrid/mrr'||k==='hybrid/p95_ms').map(([k,v])=>card(k,metricFormat(k,v))).join('')}</div>${num(current.correctness)?donut(current.correctness,current.cases):''}${suite!=='retrieval'&&records.length>1?Object.keys(current).filter(k=>num(current[k])).map(k=>metricHistory(records,k,k)).join(''):''}<p class="muted">First attempt: ${esc(first.run.label)} · ${esc(first.result.status)}. Formal comparable completed baseline: ${esc(baseline?.run.label??'None')}.</p>${detail('Exact baseline comparison',metricTable(current,baseline?.result.metrics))}<h4>Experiment archive</h4><div class="run-grid">${records.map(r=>`<div class="run"><div class="heading"><h4>${esc(r.stage)}</h4>${badge(r.result.status)}</div><p class="muted">${esc(r.run.label)} · ${esc(stamp(r.run.timestamp))}</p><p>${esc(stageNote(r))}</p>${detail('Metrics',raw(r.result.metrics))}${detail('Configuration',raw(r.result.config))}${detail('Evaluation cases',raw(r.result.cases))}${detail('Findings / failure details',raw(r.result.findings??r.result.error??[]))}${detail('Raw experiment',raw(r))}</div>`).join('')}</div></div>`;
}
async function loadBenchmarks() {
  const archive=await api('/api/benchmarks'), groups={};
  for(const run of archive.runs)for(const [suite,result] of Object.entries(run.suites||{})){const records=groups[suite]??=[]; const record={run:{label:run.label,timestamp:run.timestamp,environment:run.environment,report:run.report},result}; record.stage=stage(suite,record,records.at(-1),records.length); records.push(record);}
  const latest=s=>groups[s]?.at(-1)?.result.metrics||{}; const r=latest('retrieval'), a=latest('agent'), t=latest('tools'), b=latest('actions'), l=latest('llm');
  $('bench-overview').innerHTML=[['Hybrid Recall@5',percent(r['hybrid/recall']),'Current retrieval coverage'],['Hybrid MRR',fmt(r['hybrid/mrr']),'First relevant result ranking'],['Agent correctness',percent(a.correctness),`${fmt(a.cases)} live scenarios`],['Agent mean latency',num(a.mean_ms)?`${fmt(a.mean_ms/1000)} s`:'—','Complete investigations'],['Tools correctness',percent(t.correctness),`${fmt(t.cases)} cases`],['Action correctness',percent(b.correctness),`${fmt(b.cases)} cases`],['LLM requests',fmt(l.completed_requests),'Standalone completed requests']].map(([k,v,n])=>card(k,v,n)).join('');
  $('bench-content').innerHTML=Object.keys(suiteTitles).filter(s=>groups[s]).map(s=>suiteSection(s,groups[s])).join('')||'<div class="panel">No recorded benchmark experiments.</div>';
}
document.querySelectorAll('[data-tab]').forEach(button=>button.addEventListener('click',safe(async()=>{document.querySelectorAll('[data-tab]').forEach(b=>b.classList.toggle('active',b===button)); document.querySelectorAll('.tab').forEach(t=>t.hidden=t.id!==button.dataset.tab); if(button.dataset.tab==='approvals')await loadActions(); if(button.dataset.tab==='benchmarks')await loadBenchmarks();})));
$('new-session').onclick=safe(newSession); $('resume').onclick=safe(()=>useSession($('resume-id').value.trim())); $('preset').onchange=()=>$('complaint').value=$('preset').value;
$('submit').onclick=safe(submit); $('replay').onclick=()=>openTrace($('tickets').value); $('refresh-actions').onclick=safe(loadActions); $('action-filter').onchange=renderActions; $('refresh-benchmarks').onclick=safe(loadBenchmarks);
$('timeline').onclick=e=>{const b=e.target.closest('[data-event]'); if(b)selectEvent(b.dataset.event);}; $('inspect-tabs').onclick=e=>{const b=e.target.closest('[data-inspect]');if(b){inspect=b.dataset.inspect;renderInspector();}};
$('resolution').onclick=e=>{if(e.target.id==='go-approvals')document.querySelector('[data-tab="approvals"]').click();};
$('actions').onclick=safe(async e=>{const b=e.target.closest('[data-decision]');if(b)await decide(b);});
(async()=>{try{await loadSummary();const saved=localStorage.getItem('support.session');if(saved){try{await useSession(saved);}catch(error){if(error.status!==404)throw error;localStorage.removeItem('support.session');await newSession();}}else await newSession();}catch(error){$('health').textContent='Check service';fail(error);}})();
