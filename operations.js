function extraSettings() {
  const c = snapshot.config;
  return `<section class="panel form-card" style="margin-top:15px"><h3>Adaptive question tree</h3>
    <p>Questions run in order. A <code>when</code> condition must match answers to earlier questions. Changes apply to new learning sessions.</p>
    <form id="tree-form"><div class="field"><label>Question tree (JSON)</label><textarea class="code-editor" name="tree" required>${esc(JSON.stringify(c.questionTree,null,2))}</textarea></div>
    <div class="settings-save"><button class="button button-primary">Validate and save tree</button></div></form></section>
    <section class="panel form-card" style="margin-top:15px"><h3>Engagement policy</h3><p>Thresholds are measured from the last recorded activity. All messages respect the delivery window.</p>
    <form id="engagement-policy"><div class="field-grid">${[['studyHours','Study log interval'],['parentDelayHours','Parent follow-up delay'],['inactivityHours','CRO inactivity threshold']].map(([k,label])=>`<div class="field"><label>${label} (hours)</label><input name="${k}" type="number" min="1" max="720" value="${c.engagement[k]}" required></div>`).join('')}</div><div class="settings-save"><button class="button button-primary">Save engagement policy</button></div></form></section>`;
}

function engagementPage() {
  const students = snapshot.students.filter(s=>s.stage==='active');
  const learningDone=students.filter(s=>s.learningComplete).length;
  const monitored=students.filter(s=>s.engagement).length;
  const nudges=snapshot.notifications.filter(n=>n.type==='Study log due'||n.type==='Study log overdue (parent)'||n.type==='Missed session').length;
  const alerts=students.filter(s=>s.engagement?.inactivityAlertAt).length;
  return head('Learning & engagement','Open a student’s adaptive onboarding, record activity, and inspect automated nudges.') +
    `<div class="metric-grid">${metric('LEARNING COMPLETE',learningDone,'Adaptive sessions finished','✓','teal')}${metric('MONITORED',monitored,'Engagement automation active','◉','blue')}${metric('NUDGE ATTEMPTS',nudges,'Study and session messages','↗','amber')}${metric('INACTIVITY ALERTS',alerts,'Students currently escalated','!','red')}</div>` +
    `<section class="panel form-card"><h3>Student learning and monitoring</h3><p>Monitoring starts when adaptive onboarding is complete. Use the demo controls to simulate study logs and sessions.</p>
    ${students.length ? students.map(s=>`<article class="engagement-card"><h3>${esc(s.name)}</h3>
      <p>${s.learningComplete?'Adaptive onboarding complete':s.learningLink?'Adaptive onboarding in progress':'Learning session not started'} · ${s.paused?'Automation paused':'Automation active'}</p>
      <div class="op-actions">${s.learningLink?`<a class="button button-light" href="${esc(s.learningLink)}" target="_blank" rel="noopener">Open student portal ↗</a><button class="button button-light" data-op="learning" data-id="${esc(s.id)}">Refresh portal link</button>`:`<button class="button button-primary" data-op="learning" data-id="${esc(s.id)}">Start learning</button>`}
      <button class="button button-light" data-action="pause" data-id="${esc(s.id)}">${s.paused?'Resume':'Pause'}</button></div>
      ${s.engagement?`<div class="op-actions"><button class="button button-light" data-op="study" data-id="${esc(s.id)}">Record study log</button><button class="button button-light" data-op="activity" data-id="${esc(s.id)}">Record activity</button>
      <button class="button button-light" data-op="class" data-id="${esc(s.id)}">Schedule class + 2h</button><button class="button button-light" data-op="mentor" data-id="${esc(s.id)}">Schedule mentor + 2h</button></div>
      <p>Last study log · ${fmtTime(s.engagement.lastStudyAt)} IST · Last activity · ${fmtTime(s.engagement.lastActivityAt)} IST</p>
      ${s.engagement.inactivityAlertAt?'<p class="stage-badge attention">Inactivity escalated</p>':''}
      ${s.engagement.sessions.map(x=>`<div class="check-row"><span>${esc(x.type)} · ${fmtTime(x.dueAt)} IST · ${esc(x.status)}</span>${x.status!=='completed'?`<button class="inline-action" data-op="complete" data-id="${esc(s.id)}" data-session="${esc(x.id)}">Mark complete</button>`:''}</div>`).join('')}
      <details><summary>Engagement history (${s.engagement.history.length})</summary>${s.engagement.history.map(h=>`<p>${fmtTime(h.at)} · ${esc(h.event)}</p>`).join('')}</details>`:''}</article>`).join(''):'<p>No students have completed first login yet.</p>'}</section>`;
}

async function learningPortal(token) {
  try { renderLearning(token, await api(`/api/learn/${encodeURIComponent(token)}`)); }
  catch (error) { app.innerHTML=`<div class="portal-wrap"><section class="portal-card"><h1>Learning link unavailable</h1><p>${esc(error.message)}</p></section></div>`; }
}

function renderLearning(token, data) {
  const q=data.question;
  app.innerHTML=`<div class="portal-wrap"><section class="portal-card"><div class="brand"><div class="brand-mark">a</div><div class="brand-name">alcovia</div></div>
    <span class="portal-tag">Student learning</span><h1>${esc(data.studentName)}</h1>
    ${q?`<p class="portal-lead">${esc(q.text)}</p><form id="learning-form" data-token="${esc(token)}" data-question="${esc(q.id)}">
    ${q.options.map(o=>`<label class="check-row"><span>${esc(o)}</span><input type="radio" name="answer" value="${esc(o)}" required></label>`).join('')}
    <div class="settings-save"><button class="button button-primary">Continue →</button></div></form>`:
    `<p class="portal-lead">Your adaptive onboarding is complete. Your engagement monitoring is now active.</p>
    <button class="button button-primary" data-op="student-study" data-token="${esc(token)}">Submit study log</button>
    <button class="button button-light" data-op="student-activity" data-token="${esc(token)}">Record activity</button>`}</section></div>`;
}

document.addEventListener('click', async event=>{
  const button=event.target.closest('[data-op]'); if(!button)return;
  const op=button.dataset.op;
  try {
    if(op.startsWith('student-')){
      const result=await api(`/api/learn/${encodeURIComponent(button.dataset.token)}/activity`,{method:'POST',body:JSON.stringify({event:op.slice(8)})});
      renderLearning(button.dataset.token,result);toast('Activity recorded');return;
    }
    const id=button.dataset.id;
    if(op==='learning') snapshot=await api(`/api/students/${id}/learning`,{method:'POST',body:'{}'});
    else {
      const payload=op==='class'||op==='mentor'?{event:'session_add',type:op,hours:2}:op==='complete'?{event:'session_complete',sessionId:button.dataset.session}:{event:op};
      snapshot=await api(`/api/students/${id}/engagement`,{method:'POST',body:JSON.stringify(payload)});
    }
    render();toast('Student updated');
  }catch(error){toast(error.message,true);}
});

document.addEventListener('submit', async event=>{
  const form=event.target;
  if(!['tree-form','engagement-policy','learning-form'].includes(form.id))return;
  event.preventDefault();
  try{
    const fields=Object.fromEntries(new FormData(form).entries());
    if(form.id==='learning-form'){
      const result=await api(`/api/learn/${encodeURIComponent(form.dataset.token)}`,{method:'POST',body:JSON.stringify({questionId:form.dataset.question,answer:fields.answer})});
      renderLearning(form.dataset.token,result);return;
    }
    const payload=form.id==='tree-form'?{questionTree:JSON.parse(fields.tree)}:{engagement:Object.fromEntries(Object.entries(fields).map(([k,v])=>[k,Number(v)]))};
    snapshot=await api('/api/config',{method:'PUT',body:JSON.stringify(payload)});render();toast('Settings saved');
  }catch(error){toast(error.message,true);}
});
