// Educational replay only. No merchant data or remote execution.
(() => {
 const roles=[
 ['Review lead','Scope the request','Record both revisions, agree on a business question and assign independent reviewers. Hold the recommendation if evidence is missing.','Test plan → business analyst and guardrails reviewer'],
 ['Business analyst','Define the expected decision','Translate a customer journey into a fixture with identifiers, amounts, source events and expected outcomes. Separate an unsupported workflow from a defect.','Acceptance criteria → developer and harness engineer'],
 ['Guardrails reviewer','Define what must stay safe','Check read-only access, evidence freshness, replay handling and approval boundaries. Require an investigation if evidence changes or a required source is unavailable.','Failure conditions → developer and QA'],
 ['Developer','Change the decision logic','Trace the failing fixture to its reader or rule. Implement a narrow change with unit tests and leave unrelated provider actions disabled.','Patch and unit tests → independent harness'],
 ['Harness engineer','Make the case reproducible','Build isolated SQLite fixtures, control time and replay the same events in different orders. Compare the observed decision with a fixed expectation and block external connections during sandbox checks.','Repeatable test and observed result → QA'],
 ['QA engineer','Check for regressions','Run the Python suites, JavaScript tests and browser checks. Test positive, negative and delayed inputs. A failing case goes back to the developer with its smallest reproducer.','Pass, fail or untested → evaluator'],
 ['Evaluator','Measure the evidence','Track detection and recovery separately. In the synthetic suite all 100 rule types have detection examples. 83 also have paired incomplete and complete correction checks. These counts cannot establish field accuracy.','Coverage and remaining risks → review lead'],
 ['Review lead','Decide what is ready','Compare the results with the acceptance criteria. Return failures for another development cycle. Record what passed, what remains untested and what a person must approve.','Recommendation → maintainer']
 ]
 const examples=[
 ['Late duplicate','A looks complete while B is still waiting.','If a second A appears before B clears, require review.','A failed final read must never result in success.','Re-read all targets inside one SQLite transaction before a pass.','Insert another A between polls and let B complete.','Check that the final scan returns duplicate for A.','A fresh snapshot catches this race. Later changes remain possible.','Use the SQLite gate or supply a consistent snapshot callback.'],
 ['Split payment','A $12 order has a $9 capture and a $3 capture.','Only accept a split that a separate trusted checkout ledger confirms.','A matching sum alone is insufficient. Require fresh evidence for every capture ID, amount and currency.','Compare the independent allocation with the active captures.','Replay the same payment notification, then add a distinct payment.','Check the authorized split, expired evidence and a wrong currency.','Count correct matches and false alerts separately. No merchant accuracy estimate is available.','Keep the duplicate warning unless every allocation matches.'],
 ['Evidence changes','An operator reviewed two payments. A third arrives.','Ask the operator to review the changed case again.','An earlier approval must not authorize dispatch on new evidence.','Return the case to open and record review_invalidated.','Replay the original records and add a third capture.','Confirm unchanged evidence preserves review and new evidence reopens the case.','Check that the change appears in the audit history without erasing earlier entries.','Require a fresh review before relying on the case.']
 ]
 const root=document.querySelector('#team')
 const find=s=>root.querySelector(s)
 let step=0,timer=null
 const select=find('select'), play=find('.teamPlay')
 examples.forEach(a=>select.add(new Option(a[0])))
 const buttons=roles.map(([role],i)=>{
  const b=document.createElement('button')
  b.textContent=(i+1)+'  '+role
  b.onclick=()=>{stopRun();render(i)}
  find('.roles').append(b)
  return b
 })
 function stopRun(){clearInterval(timer);timer=null;play.textContent=step===7?'↻ Replay':'▶ Play handoffs'}
 function render(i){
  step=i
  const [role,title,task,send]=roles[i]
  buttons.forEach((b,j)=>{if(j===i)b.setAttribute('aria-current','step');else b.removeAttribute('aria-current')})
  find('small.phase').textContent=(i+1)+' / 8   ·   '+role
  find('h3').textContent=title
  find('.job').textContent=task
  find('.sample').textContent=examples[select.selectedIndex][i+1]
  find('.handoff').textContent=send
  find('.teamPrev').disabled=i===0;find('.teamNext').disabled=i===7
  if(!matchMedia('(prefers-reduced-motion: reduce)').matches)find('.handoff').animate([{opacity:.3,transform:'translateY(6px)'},{opacity:1,transform:'translateY(0)'}],{duration:480})
  if(i===7)stopRun()
  else if(!timer)play.textContent='▶ Play handoffs'
 }
 play.onclick=()=>{
  if(timer)return stopRun()
  if(step===7)render(0)
  stop();haltCase();document.querySelector('video').pause()
  play.textContent='Ⅱ Pause'
  timer=setInterval(()=>render(step+1),12000)
 }
 find('.teamPrev').onclick=()=>{stopRun();render(step-1)}
 find('.teamNext').onclick=()=>{stopRun();render(step+1)}
 select.onchange=()=>{stopRun();render(0)}
 window.addEventListener('hashchange',stopRun)
 document.addEventListener('visibilitychange',()=>{if(document.hidden)stopRun()})
 for(const id of ['play','run','intro'])document.getElementById(id).addEventListener('click',stopRun)
 render(0)
 if(location.hash==='#team')root.scrollIntoView()
})()
