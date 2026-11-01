/* Shared board/component AI instruction dialog. All reviewer text stays plain text. */
(()=>{
 if(window.createReviewInstructionDialog)return;
 window.createReviewInstructionDialog=(prefix,noun,parent=document.body)=>{
  const dialog=document.createElement('dialog');dialog.id=prefix+'-dialog';dialog.className='review-instruction-dialog';dialog.setAttribute('aria-labelledby',prefix+'-title');
  dialog.innerHTML=`<form id="${prefix}-form"><h2 id="${prefix}-title"></h2><p id="${prefix}-warning" class="instruction-warning" role="alert" hidden></p><p>These instructions are saved for the AI to read with the selected ${noun}. Saving does not start automatic work.</p><ul id="${prefix}-items" class="instruction-items"></ul><label for="${prefix}-message">Instructions for AI (optional)</label><textarea id="${prefix}-message" maxlength="4000" rows="5" placeholder="Describe what you want done, constraints, or what needs checking."></textarea><p id="${prefix}-hint" class="instruction-hint"></p><p id="${prefix}-error" class="instruction-error" role="alert"></p><div class="finding-actions"><button id="${prefix}-clear" type="button">Clear instructions</button><button id="${prefix}-cancel" type="button">Cancel</button><button id="${prefix}-save" type="submit"></button></div></form>`;
  parent.append(dialog);const get=name=>dialog.querySelector('#'+prefix+'-'+name),field=get('message');let state=null,busy=false,dirty=false;
  function hint(){
   if(!state)return;const clearing=dirty&&!field.value.trim()&&state.items.some(i=>i.message);
   get('hint').textContent=clearing?'Saving will clear the instructions for every listed item.':state.mixed&&!dirty?'These items have different instructions. Leave the field untouched to keep each message, or enter one shared message to replace them.':'You can edit this message before saving. Up to 4,000 characters; instructions are separate from Ignore reasons.';
   get('save').textContent=(state.editOnly?'Save instructions for ':'Assign to AI: ')+state.items.length+' '+noun+(clearing?' — clear messages':'');
  }
  get('clear').onclick=()=>{field.value='';dirty=true;hint();field.focus();};field.oninput=()=>{dirty=true;hint();};get('cancel').onclick=()=>dialog.close();
  dialog.addEventListener('cancel',e=>{if(busy)e.preventDefault();});dialog.addEventListener('close',()=>{state=null;});
  get('form').onsubmit=async e=>{
   e.preventDefault();if(!state||busy)return;busy=true;const saved=state;for(const name of ['save','cancel','clear'])get(name).disabled=true;field.disabled=true;get('error').textContent='';
   const request={items:saved.items.map(i=>({finding_id:i.finding_id,expected_revision:i.expected_revision,expected_instruction_revision:i.expected_instruction_revision})),message:saved.mixed&&!dirty?null:field.value.trim(),edit_only:!!saved.editOnly};
   try{const result=await saved.onSave(request);if(result===false)throw Error('Instructions could not be saved.');dialog.close();}
   catch(error){get('error').textContent=error.message+' Your draft is retained. If another view changed these items, copy your draft and reopen this dialog to load the latest state.';}
   finally{busy=false;for(const name of ['save','cancel','clear'])get(name).disabled=false;field.disabled=false;}
  };
  return {element:dialog,open(options){
   if(busy||dialog.open||!options.items.length)return;state={...options,items:options.items.map(i=>({...i,message:i.message||''}))};const messages=[...new Set(state.items.map(i=>i.message))];state.mixed=messages.length>1;dirty=false;
   get('title').textContent=state.editOnly?'Edit AI instructions':'Assign selected '+noun+' to AI';get('warning').hidden=state.items.length<2;get('warning').textContent=`You selected ${state.items.length} ${noun}. A new message will be applied to ALL items below, replacing their existing instructions. Check the list before saving.`;
   get('items').replaceChildren();for(const item of state.items){const li=document.createElement('li');li.dataset.instructionFindingId=item.finding_id;const name=document.createElement('strong');name.textContent=item.label;li.append(name);
    if(item.message){const d=document.createElement('details'),summary=document.createElement('summary'),text=document.createElement('p');summary.textContent='Current AI instructions';text.className='ai-instruction-text';text.textContent=item.message;d.append(summary,text);li.append(d);}
    if(item.needs_review){const p=document.createElement('p');p.textContent='These instructions came from changed finding evidence. Review them before reusing them.';li.append(p);}
    if(item.ignored){const p=document.createElement('p');p.textContent='This item remains ignored. Restore it separately when it should become active.';li.append(p);}get('items').append(li);
   }
   field.value=messages.length===1?messages[0]:'';get('error').textContent='';hint();dialog.showModal();field.focus();
  }};
 };
})();
