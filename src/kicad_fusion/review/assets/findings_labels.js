/* Adopted from the sibling review implementation (same page platform, same DOM
   id contract); source and deltas are recorded in vendor/PROVENANCE.md. */
/* Screen-space reference callouts for the active finding. Review-only, no CAD ink. */
(()=>{
    const stage=document.querySelector('.stage'),layer=document.createElement('div');
    layer.id='finding-annotations';layer.setAttribute('aria-live','polite');stage.append(layer);
    // Keep face controls within reach even when the page toolbar has scrolled away.
    // The combined template already owns this container. A second one with
    // the same id covers the X-ray/zoom controls that display_controls moves
    // into the first, so programmatic changes work while mouse clicks fail.
    const faces=$('board-face-controls')||document.createElement('div');faces.id='board-face-controls';
    faces.setAttribute('role','group');faces.setAttribute('aria-label','Board view');
    faces.append($('top'),$('bottom'));
    stage.append(faces);
    // Mirror about the inspected component or the common bounds of a finding
    // group. Suggested spare space is not part of the physical group anchor.
    const originalShow=show;
    show=function(next,keepView=false){
        const saved=[...view],changing=next!==side;
        let anchor=null;
        if(changing&&keepView){
            const f=findingById.get(chosenFinding);
            const component=DATA.components.find(c=>c.reference===selected);
            const group=(f?.kind==='routing_detour'||f?.connection)?[]:component?[component]:DATA.components.filter(c=>f?.references.includes(c.reference));
            const bounds=group.length?[
                Math.min(...group.map(c=>c.bounds[0])),Math.min(...group.map(c=>c.bounds[1])),
                Math.max(...group.map(c=>c.bounds[2])),Math.max(...group.map(c=>c.bounds[3]))
            ]:f?.bounds;
            if(bounds){
                const x=(bounds[0]+bounds[2])/2,y=(bounds[1]+bounds[3])/2;
                const oldX=side==='bottom'?DATA.width-x:x;
                if(oldX>=view[0]&&oldX<=view[0]+view[2]&&y>=view[1]&&y<=view[1]+view[3])
                    anchor={x,oldX};
            }
        }
        originalShow(next,keepView);
        if(anchor){
            const newX=next==='bottom'?DATA.width-anchor.x:anchor.x;
            view=[saved[0]+newX-anchor.oldX,saved[1],saved[2],saved[3]];updateView();
        }
    };
    const markers=document.createElement('div');markers.id='finding-number-markers';stage.append(markers);
    const markerLines=document.createElementNS(svgNS,'svg');markerLines.classList.add('finding-label-leaders');markers.append(markerLines);
    const markerNodes=new Map();let markerDrag=null,swallowMarkerClick=false;
    markers.addEventListener('wheel',e=>{e.preventDefault();zoom(Math.exp(Math.max(-200,Math.min(200,e.deltaY))*.004),point(e));tooltip.hidden=true;},{passive:false});
    markers.addEventListener('pointerdown',e=>{
        const node=e.target.closest('[data-finding-marker]');if(e.button!==0||!node)return;
        swallowMarkerClick=false;markerDrag={id:e.pointerId,node,p:point(e),start:[e.clientX,e.clientY],moved:false};
        node.setPointerCapture(e.pointerId);board.classList.add('dragging');tooltip.hidden=true;
    });
    markers.addEventListener('pointermove',e=>{
        if(!markerDrag||markerDrag.id!==e.pointerId)return;
        if(Math.hypot(e.clientX-markerDrag.start[0],e.clientY-markerDrag.start[1])>3)markerDrag.moved=true;
        if(!markerDrag.moved)return;
        const p=point(e);view[0]+=markerDrag.p.x-p.x;view[1]+=markerDrag.p.y-p.y;updateView();
    });
    const finishMarkerDrag=e=>{
        if(!markerDrag||markerDrag.id!==e.pointerId)return;
        const previous=markerDrag;markerDrag=null;swallowMarkerClick=previous.moved;
        if(previous.node.hasPointerCapture(e.pointerId))previous.node.releasePointerCapture(e.pointerId);
        board.classList.remove('dragging');updateView();
    };
    markers.addEventListener('pointerup',finishMarkerDrag);markers.addEventListener('pointercancel',finishMarkerDrag);
    function drawMarkers(frame,sr,local){
        markerLines.replaceChildren();
        // Reserve the caption area even without selection, so selecting a marker
        // does not move it under the pointer and break double-click interaction.
        const small=matchMedia('(max-width:540px)').matches;
        const obstacles=[local(faces),local($('overview')),
            {left:8,top:local(faces).bottom+8,right:Math.min(488,stage.clientWidth-8),bottom:local(faces).bottom+(small?112:88)}];
        const placed=[],displayed=[],retained=new Set(),matrix=projection.getScreenCTM(),rows=selectedFindings.size?matchingFindings():[];
        // Keep relevant component hit areas accessible for hover/copy. This set
        // is independent of selection, so a first click cannot move its badge.
        const protectedRefs=new Set(rows.filter(f=>onFindingFace(f,side)).flatMap(f=>detourReferences(f)));
        for(const c of DATA.components){
            if(!protectedRefs.has(c.reference))continue;
            const p=board.createSVGPoint();p.x=c.bounds[0];p.y=c.bounds[1];const a=p.matrixTransform(matrix);p.x=c.bounds[2];p.y=c.bounds[3];const b=p.matrixTransform(matrix);
            const box={left:Math.min(a.x,b.x)-sr.left,right:Math.max(a.x,b.x)-sr.left,top:Math.min(a.y,b.y)-sr.top,bottom:Math.max(a.y,b.y)-sr.top};
            if(overlap(box,frame)>0)obstacles.push(box);
        }
        for(const f of rows){
            if(!onFindingFace(f,side))continue;
            const b=f.bounds,p=board.createSVGPoint();p.x=b[0];p.y=b[1];const a=p.matrixTransform(matrix);p.x=b[2];p.y=b[3];const z=p.matrixTransform(matrix);
            const bounds={left:Math.min(a.x,z.x)-sr.left,right:Math.max(a.x,z.x)-sr.left,top:Math.min(a.y,z.y)-sr.top,bottom:Math.max(a.y,z.y)-sr.top};
            if(overlap(bounds,frame)<=0)continue;
            const candidate=f.kind==='crowding'?DATA.components.find(c=>c.reference===f.metrics.reference):null;
            let origin={x:(bounds.left+bounds.right)/2,y:(bounds.top+bounds.bottom)/2};
            if(candidate){p.x=(candidate.bounds[0]+candidate.bounds[2])/2;p.y=(candidate.bounds[1]+candidate.bounds[3])/2;const q=p.matrixTransform(matrix);origin={x:q.x-sr.left,y:q.y-sr.top};}
            const cx=clamp(origin.x,frame.left,frame.right),cy=clamp(origin.y,frame.top,frame.bottom),size=28,gap=4;
            let best=null;
            const consider=(x,y)=>{
                x=clamp(x,frame.left,frame.right-size);y=clamp(y,frame.top,frame.bottom-size);
                const box={left:x,top:y,right:x+size,bottom:y+size};
                const inflated={left:x-gap,top:y-gap,right:x+size+gap,bottom:y+size+gap};
                if(placed.some(other=>overlap(inflated,other)>0)||obstacles.some(other=>overlap(inflated,other)>0))return;
                const score=Math.hypot(x+size/2-cx,y+size/2-cy);
                if(!best||score<best.score)best={...box,score};
            };
            consider(cx-size/2,cy-size/2);
            for(let radius=32;!best&&radius<Math.max(stage.clientWidth,stage.clientHeight);radius+=32){
                for(let angle=0;angle<16;angle++){const t=angle*Math.PI/8;consider(cx+radius*Math.cos(t)-size/2,cy+radius*Math.sin(t)-size/2);}
            }
            // Exhaust the available pixel grid before permitting a crowded badge;
            // never silently drop a finding when the viewport is exceptionally small.
            if(!best)for(let y=frame.top;y+size<=frame.bottom;y+=size+gap)for(let x=frame.left;x+size<=frame.right;x+=size+gap)consider(x,y);
            if(!best)best={left:clamp(cx-size/2,frame.left,frame.right-size),top:clamp(cy-size/2,frame.top,frame.bottom-size)};
            best.right=best.left+size;best.bottom=best.top+size;placed.push(best);
            // Lay out all matching findings for stable click/double-click targets,
            // but draw badges and leaders only for the current selection.
            if(!selectedFindings.has(f.id))continue;
            displayed.push(best);retained.add(f.id);
            let button=markerNodes.get(f.id);
            if(!button){
                button=document.createElement('button');button.type='button';button.dataset.findingMarker=f.id;
                button.addEventListener('click',e=>{if(swallowMarkerClick){swallowMarkerClick=false;return;}handleFindingSelection(f.id,e,false);});
                button.addEventListener('dblclick',e=>{e.preventDefault();selectFinding(f.id,true,true);});
                button.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();selectFinding(f.id,true,true);}});
                markerNodes.set(f.id,button);markers.append(button);
            }
            button.hidden=false;button.className='finding-marker '+f.severity+(chosenFinding===f.id?' active':'');
            button.textContent=String(findingNumbers.get(f.id));button.title='Finding '+button.textContent+': '+f.title+' — double-click to zoom';button.setAttribute('aria-label',button.title);button.setAttribute('aria-pressed',String(selectedFindings.has(f.id)));
            button.style.left=best.left+'px';button.style.top=best.top+'px';
            const line=document.createElementNS(svgNS,'line');line.dataset.findingLeader=f.id;if(candidate)line.dataset.anchorReference=candidate.reference;line.setAttribute('x1',cx);line.setAttribute('y1',cy);line.setAttribute('x2',clamp(cx,best.left,best.right));line.setAttribute('y2',clamp(cy,best.top,best.bottom));line.setAttribute('stroke',chosenFinding===f.id?'#d4fff1':'#dcad5b');markerLines.append(line);
        }
        for(const [id,node] of markerNodes)if(!retained.has(id)){
            if(markerDrag?.node===node)node.hidden=true;
            else{node.remove();markerNodes.delete(id);}
        }
        return displayed;
    }
    const palette=['#67e5d1','#ffd17b','#9baaff'];
    const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
    const overlap=(a,b)=>Math.max(0,Math.min(a.right,b.right)-Math.max(a.left,b.left))*Math.max(0,Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top));
    function render(){
        for(const face of ['top','bottom'])$(face).setAttribute('aria-pressed',String(side===face));
        layer.replaceChildren();
        const f=findingById.get(chosenFinding);
        const sr=stage.getBoundingClientRect(),br=board.getBoundingClientRect();
        if(br.width<=0||br.height<=0)return;
        const frame={left:br.left-sr.left+5,top:br.top-sr.top+5,right:br.right-sr.left-5,bottom:br.bottom-sr.top-5};
        const local=el=>{const r=el.getBoundingClientRect();return {left:r.left-sr.left,top:r.top-sr.top,right:r.right-sr.left,bottom:r.bottom-sr.top};};
        const markerBoxes=drawMarkers(frame,sr,local);
        if(!f||!selectedFindings.has(f.id))return;
        const caption=document.createElement('div');caption.className='finding-annotation-caption';
        const index=findingNumbers.get(f.id);
        const heading=document.createElement('strong');heading.textContent=(index?'Finding '+index+': ':'Finding: ')+f.title;
        const detail=document.createElement('span');
        detail.textContent=selectedFindings.size>1?selectedFindings.size+' selected; labels identify the active group.':f.side==='top'?'Top side':'Bottom side';
        if(f.kind==='crowding')detail.textContent+=' · '+f.metrics.reference+' is the candidate; others are neighbours.';
        if($('finding-previous').checked&&f.previous)detail.textContent='Historical placement · '+detail.textContent;
        const routeContext=routeComponentContext(f);
        if(routeContext){
            const refs=detourReferences(f),shown=refs.slice(0,6).map(ref=>{
                const face=routeContext.net_contacts.find(p=>p.reference===ref).component_side;
                return ref+' ('+(face==='top'?'Top':'Bottom')+')';
            });
            detail.textContent='Connected: '+(shown.join(' · ')||'no component pads')+(refs.length>6?' · +'+(refs.length-6)+' more':'');
            if(routeContext.net_contacts.some(p=>p.component_side!==side)&&(!$('xray').checked||Number($('opacity').value)<=0))detail.textContent+=' · Opposite-side parts hidden; enable X-ray or flip the board.';
        }else if(f.side!==side)detail.textContent+=' · Active group is on the other side; use Zoom to finding.';
        caption.append(heading,detail);layer.append(caption);
        if(!routeContext&&f.side!==side)return;
        const selectedGroup=$('finding-highlight');if(!selectedGroup)return;
        const targets=[];
        for(const [i,ref] of detourReferences(f).entries()){
            const node=[...selectedGroup.querySelectorAll('[data-finding-body]')].find(n=>n.dataset.findingBody===ref);
            if(!node)continue;
            const role=f.kind==='crowding'?(ref===f.metrics.reference?'candidate':'neighbour'):'component';
            if(routeContext){
                const pads=routeContext.net_contacts.filter(p=>p.reference===ref),face=node.dataset.componentSide;
                const touching=pads.filter(p=>routeContext.section_contacts.includes(p.label));
                targets.push({ref,role:'route-component',node,color:detourColors[i%detourColors.length],
                    text:ref+' · '+(face==='top'?'Top':'Bottom'),
                    subtext:touching.length?'Route pads: '+touching.map(p=>p.pad).join(', '):'Same net; beyond highlighted section'});
            }else targets.push({ref,role,node,color:palette[i%palette.length],text:ref+(role==='candidate'?' · candidate':'')});
        }
        for(const item of selectedGroup.querySelectorAll('[data-finding-land]')){
            const ref=item.dataset.findingLand;targets.push({ref,role:'pad',node:item,color:'#80baff',text:ref+' · pad'});
        }
        const sample=selectedGroup.querySelector('.crowding-sample');
        if(sample)targets.push({ref:f.metrics.reference,role:'space-sample',node:sample,color:'#80baff',text:f.metrics.reference+' space sample',subtext:'Not a routed placement'});
        const obstacles=[...markerBoxes,local(caption),local(faces),local($('overview')),...targets.map(t=>local(t.node))];
        const placed=[],lines=document.createElementNS(svgNS,'svg');lines.classList.add('finding-label-leaders');layer.prepend(lines);
        for(const target of targets){
            const r=local(target.node),cx=(r.left+r.right)/2,cy=(r.top+r.bottom)/2;
            if(r.right<frame.left||r.left>frame.right||r.bottom<frame.top||r.top>frame.bottom)continue;
            const label=document.createElement('div');label.className='finding-component-label';label.dataset.labelReference=target.ref;label.dataset.labelRole=target.role;label.style.setProperty('--finding-color',target.color);
            const text=document.createElement('strong');text.textContent=target.text;label.append(text);
            if(target.subtext){const small=document.createElement('span');small.textContent=target.subtext;label.append(small);}
            layer.append(label);const w=label.offsetWidth,h=label.offsetHeight,gap=10;
            const candidates=[[r.right+gap,cy-h/2],[r.left-gap-w,cy-h/2],[cx-w/2,r.top-gap-h],[cx-w/2,r.bottom+gap],
                [r.right+gap,r.top-h-gap],[r.left-w-gap,r.top-h-gap],[r.right+gap,r.bottom+gap],[r.left-w-gap,r.bottom+gap]];
            let best=null;
            for(const [rawx,rawy] of candidates){
                const x=clamp(rawx,frame.left,frame.right-w),y=clamp(rawy,frame.top,frame.bottom-h);
                const box={left:x,top:y,right:x+w,bottom:y+h};
                const score=placed.reduce((sum,p)=>sum+100*overlap(box,p),0)+obstacles.reduce((sum,p)=>sum+10*overlap(box,p),0)+Math.hypot(x+w/2-cx,y+h/2-cy);
                if(best===null||score<best.score)best={...box,score};
            }
            label.style.left=best.left+'px';label.style.top=best.top+'px';placed.push(best);
            const lx=clamp(cx,best.left,best.right),ly=clamp(cy,best.top,best.bottom);
            const tx=clamp(lx,r.left,r.right),ty=clamp(ly,r.top,r.bottom);
            const line=document.createElementNS(svgNS,'line');line.dataset.labelLeader=target.ref;line.setAttribute('x1',tx);line.setAttribute('y1',ty);line.setAttribute('x2',lx);line.setAttribute('y2',ly);line.setAttribute('stroke',target.color);lines.append(line);
            label.dataset.targetX=String(cx);label.dataset.targetY=String(cy);
        }
    }
    const previousLayers=updateLayers,previousView=updateView;
    updateLayers=function(){previousLayers();render();};
    updateView=function(){previousView();render();};
    new ResizeObserver(render).observe(board);
    render();
})();
