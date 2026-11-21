/* Adopted from the sibling review implementation (board3d_viewer.js) --
   their evolved branch of this build's own viewer: Trackball free
   rotation, the retargeting navigation pivot, Ctrl+left-drag pan, face
   indicator, honest board-group labels and the row-driven applyRotations.
   Source and deltas are recorded in vendor/PROVENANCE.md. */
/* Interactive GLB viewer for the release review page.
 *
 * The model URL comes from the hash-bound literal link on the page
 * (data-model mirrors the <a download> href), so the rendered model is the
 * same byte the guard hash-checks.  The viewer only *displays* the bound
 * evidence; nothing here recomputes or alters it.  Runs on the vendored
 * r147 UMD runtime (see viewer3d/SOURCES.json): THREE, THREE.GLTFLoader,
 * THREE.TrackballControls.
 */
window.startBoard3D = function () {
  const host = document.getElementById('views3d-live');
  if (!host) return;
  const canvasHost = document.getElementById('views3d-canvas');
  const note = (text) => {
    const p = document.createElement('p');
    p.className = 'muted';
    p.textContent = 'Interactive 3D view unavailable: ' + text;
    canvasHost.appendChild(p);
  };
  if (!window.THREE || !THREE.GLTFLoader || !THREE.TrackballControls) {
    note('the viewer runtime did not load.');
    return;
  }
  let renderer;
  try {
    renderer = new THREE.WebGLRenderer({ antialias: true });
  } catch (e) {
    note('WebGL is not available in this browser.');
    return;
  }
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  canvasHost.style.position = 'relative';
  canvasHost.style.height = '70vh';
  canvasHost.style.background = '#0b1117';
  canvasHost.style.border = '1px solid #2c3a49';
  canvasHost.style.borderRadius = '8px';
  canvasHost.style.overflow = 'hidden';
  canvasHost.appendChild(renderer.domElement);
  renderer.domElement.style.display = 'block';
  renderer.domElement.style.width = '100%';
  renderer.domElement.style.height = '100%';
  /* The model is ~23 MB and the render loop cannot start before its
   * geometry is flattened, so a bare 'Loading…' reads as a hang (measured
   * on the user's machine, 2026-10-31).  The status line carries the three
   * real phases: background download (shared loader progress), scene
   * building (the merge pass, no progress events of its own), and the
   * finished state naming what loaded.  A failure keeps its own line. */
  const loading = document.createElement('p');
  loading.className = 'muted';
  loading.style.position = 'absolute';
  loading.style.top = '8px';
  loading.style.left = '12px';
  loading.setAttribute('role', 'status');
  loading.setAttribute('aria-live', 'polite');
  loading.textContent = 'Loading 3D model…';
  const loadState = (text) => { loading.textContent = text; };
  canvasHost.appendChild(loading);

  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x0b1117);
  renderer.outputEncoding = THREE.sRGBEncoding;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;

  /* Even top/bottom illumination: the board reads identically from both
   * faces.  Sources: a hemisphere pair with matched sky/ground, one
   * directional from straight above and a mirrored one from straight below
   * (positions re-anchored to the model bounds after load), plus an
   * image-based environment built procedurally -- a neutral room with two
   * large matched emitter panels overhead and underneath -- so the solder
   * mask, pads and connector shells get soft PBR response instead of bare
   * diffuse.  No extra vendored asset: PMREMGenerator is core three.js. */
  const hemi = new THREE.HemisphereLight(0xd6dde4, 0xd6dde4, 0.5);
  scene.add(hemi);
  const key = new THREE.DirectionalLight(0xffffff, 0.85);
  scene.add(key, key.target = new THREE.Object3D());
  const lamp = new THREE.DirectionalLight(0xffffff, 0.85);
  scene.add(lamp, lamp.target = new THREE.Object3D());
  const CARD_R = new THREE.DirectionalLight(0xf2f6ff, 0.22);
  CARD_R.position.set(6, 3, -4);
  scene.add(CARD_R);
  const CARD_L = new THREE.DirectionalLight(0xfff2e2, 0.22);
  CARD_L.position.set(-6, 3, 4);
  scene.add(CARD_L);

  const buildEnv = () => {
    const env = new THREE.Scene();
    env.add(new THREE.Mesh(new THREE.BoxGeometry(40, 40, 40),
      new THREE.MeshBasicMaterial({ color: 0x2a313b, side: THREE.BackSide })));
    const panel = (w, h, color, intensity, px, py, pz) => {
      const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({
        color: new THREE.Color(color).multiplyScalar(intensity), side: THREE.DoubleSide,
      }));
      m.position.set(px, py, pz);
      m.lookAt(0, 0, 0);
      env.add(m);
    };
    panel(18, 18, 0xffffff, 2.6, 0, 10, 0);    // overhead dome
    panel(18, 18, 0xffffff, 2.6, 0, -10, 0);   // mirrored underlight
    panel(9, 5, 0xf2f6ff, 1.0, 9, 4, -6);      // soft side cards for shape
    panel(9, 5, 0xfff2e2, 1.0, -9, 4, 6);
    return env;
  };
  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(buildEnv(), 0.04).texture;

  const LIGHTS = {
    studio: { exposure: 0.95, hemi: 0.4, key: 0.7, lamp: 0.7, env: 1.0 },
    bright: { exposure: 1.25, hemi: 0.65, key: 0.9, lamp: 0.9, env: 1.15 },
    dusk: { exposure: 0.7, hemi: 0.12, hemiSky: 0x2c3a52, key: 0.3, keyColor: 0xffd9a8,
            lamp: 0.5, lampColor: 0x9fb8ff, env: 0.45 },
  };
  const applyLight = (name) => {
    const p = LIGHTS[name] || LIGHTS.studio;
    renderer.toneMappingExposure = p.exposure;
    hemi.intensity = p.hemi;
    hemi.color.set(p.hemiSky || 0xd6dde4);
    hemi.groundColor.set(p.hemiSky || 0xd6dde4);
    key.intensity = p.key;
    key.color.set(p.keyColor || 0xffffff);
    lamp.intensity = p.lamp;
    lamp.color.set(p.lampColor || 0xffffff);
    scene.traverse((o) => {
      if (o.isMesh && o.material && 'envMapIntensity' in o.material) {
        o.material.envMapIntensity = p.env;
      }
    });
  };
  const camera = new THREE.PerspectiveCamera(40, 2, 0.1, 5000);
  const controls = new THREE.TrackballControls(camera, renderer.domElement);
  controls.staticMoving = true; controls.rotateSpeed = 2.2; controls.keys = [];
  // The navigation pivot is independent of framing: selecting an off-centre
  // part must not turn the camera or change its magnification. Trackball's
  // internal look-at frame is followed by a fixed framing quaternion.
  const framingOffset=new THREE.Quaternion();
  const updateTrackball=controls.update.bind(controls);
  let navigationAnchor=null,hasSelectionBounds=false;
  function retargetNavigation(point) {
    if(controls.target.distanceToSquared(point)<1e-24)return;
    const displayed=camera.quaternion.clone();
    const screenUp=new THREE.Vector3(0,1,0).applyQuaternion(displayed);
    const base=new THREE.Quaternion().setFromRotationMatrix(new THREE.Matrix4().lookAt(camera.position,point,screenUp));
    controls.target.copy(point);
    camera.up.set(0,1,0).applyQuaternion(base);
    framingOffset.copy(base).invert().multiply(displayed);
    camera.quaternion.copy(displayed);camera.updateMatrixWorld(true);
  }
  controls.update=()=>{
    const changed=updateTrackball();
    camera.quaternion.multiply(framingOffset).normalize();camera.updateMatrixWorld(true);
    // Panning may move the look-at target; keep the orbit/zoom pivot attached
    // to the selected bounds while retaining that explicit pan on screen.
    if(navigationAnchor)retargetNavigation(navigationAnchor);
    return changed;
  };

  // Mouse panning is exclusively Ctrl + left-drag. Intercept that gesture
  // before TrackballControls so it cannot become a rotation or a component pick.
  // Keep the faster translation rate requested earlier; Ctrl now selects the
  // gesture rather than switching between two speeds.
  controls.noPan=true;controls.mouseButtons.RIGHT=-1;
  const panSpeed=controls.panSpeed*5;
  let panPointer=null;
  const panHint=document.createElement('span');panHint.id='board3d-pan-hint';panHint.style.cssText='position:absolute;left:12px;bottom:10px;padding:4px 8px;background:#15242bd9;color:white;border-radius:4px;pointer-events:none';panHint.textContent='Ctrl + left-drag: pan';canvasHost.appendChild(panHint);
  function endPan(event){
    if(!panPointer||(event?.pointerId!==undefined&&event.pointerId!==panPointer.id))return false;
    const id=panPointer.id;panPointer=null;panHint.textContent='Ctrl + left-drag: pan';
    if(renderer.domElement.hasPointerCapture(id))renderer.domElement.releasePointerCapture(id);
    return true;
  }
  renderer.domElement.addEventListener('pointerdown',event=>{
    if(event.pointerType==='touch')return;
    if(event.button===2){event.preventDefault();event.stopImmediatePropagation();return;}
    if(event.button===0&&event.ctrlKey){
      event.preventDefault();event.stopImmediatePropagation();controls.update();
      panPointer={id:event.pointerId,x:event.clientX,y:event.clientY};renderer.domElement.setPointerCapture(event.pointerId);panHint.textContent='Panning · Ctrl + left-drag';
    }
  },true);
  window.addEventListener('pointermove',event=>{
    if(!panPointer||event.pointerId!==panPointer.id)return;
    event.preventDefault();event.stopImmediatePropagation();
    const dx=event.clientX-panPointer.x,dy=event.clientY-panPointer.y;
    panPointer.x=event.clientX;panPointer.y=event.clientY;
    if(!(event.buttons&1)){endPan(event);return;}
    panHint.textContent=event.ctrlKey?'Panning · Ctrl + left-drag':'Pan paused · hold Ctrl';
    if(!event.ctrlKey)return; // Update coordinates while paused; never accumulate a jump.
    const b=renderer.domElement.getBoundingClientRect();if(!b.width||!b.height)return;
    const scale=camera.position.distanceTo(controls.target)*panSpeed;
    const movement=new THREE.Vector3(-dx/b.width,dy/b.height,0).applyQuaternion(camera.quaternion).multiplyScalar(scale);
    camera.position.add(movement);controls.target.add(movement);controls.update();
  },true);
  window.addEventListener('pointerup',event=>{if(endPan(event)){event.preventDefault();event.stopImmediatePropagation();}},true);
  renderer.domElement.addEventListener('pointercancel',endPan,true);
  // Chrome may emit lost capture while the button is still down. Window-level
  // movement/up handling keeps that drag alive, including outside the canvas.
  renderer.domElement.addEventListener('lostpointercapture',event=>{if(!(event.buttons&1))endPan(event);},true);
  window.addEventListener('blur',()=>endPan());
  renderer.domElement.addEventListener('pointerdown',()=>controls.handleResize(),true);
  const faceIndicator=document.createElement('span');faceIndicator.id='board3d-face';faceIndicator.style.cssText='position:absolute;right:12px;top:10px;padding:4px 8px;background:#15242bd9;color:white;border-radius:4px;pointer-events:none';canvasHost.appendChild(faceIndicator);

  let center = new THREE.Vector3();
  let radius = 1;
  // Opt-in for a page that sizes this view to its pane
  // (window.BOARD3D_OPTIONS={fit:'pane'}): a preset is framed so the model's
  // bounding box fills the canvas in its limiting direction, and a canvas
  // resize frames it again while the camera is still where the preset left
  // it. Without the option the preset distance below is unchanged.
  const fitPane=window.BOARD3D_OPTIONS?.fit==='pane';
  let modelBox=null,lastPreset=null,presetPosition=null;
  const paneDistance=(pivot,direction)=>{
    const z=direction.clone().normalize(),x=new THREE.Vector3(0,1,0).cross(z).normalize(),y=z.clone().cross(x);
    const t=Math.tan(camera.fov*Math.PI/360),aspect=camera.aspect||1;let distance=0;
    for(const cx of [modelBox.min.x,modelBox.max.x])for(const cy of [modelBox.min.y,modelBox.max.y])for(const cz of [modelBox.min.z,modelBox.max.z]){
      const corner=new THREE.Vector3(cx,cy,cz).sub(pivot),depth=corner.dot(z);
      distance=Math.max(distance,depth+Math.abs(corner.dot(y))/t,depth+Math.abs(corner.dot(x))/(t*aspect));
    }
    return distance*1.08;
  };
  const place = (elev, azim) => {
    const pivot=navigationAnchor||center;
    const framed=fitPane&&modelBox&&!hasSelectionBounds;
    const distance=hasSelectionBounds?camera.position.distanceTo(pivot):framed?paneDistance(pivot,new THREE.Vector3(Math.cos(elev)*Math.cos(azim),Math.sin(elev),Math.cos(elev)*Math.sin(azim))):radius*2.2;
    framingOffset.identity();
    camera.position.set(
      pivot.x + distance * Math.cos(elev) * Math.cos(azim),
      pivot.y + distance * Math.sin(elev),
      pivot.z + distance * Math.cos(elev) * Math.sin(azim));
    camera.up.set(0,1,0);
    controls.target.copy(pivot);
    controls.update();
    lastPreset=framed?[elev,azim]:null;presetPosition=framed?camera.position.clone():null;
  };
  const presets = {
    /* A near-vertical place() resolves its roll from the residual tilt, and
     * the tilt direction is the azim.  Measured 2026-11-01 on a served page
     * by projecting world axes to screen per preset: the adopted viewer's
     * top presets need the +pi/2 family (+x board -> screen right, +y board
     * -> screen down, as the 2D page draws); the bottom presets sit at
     * -pi/2, which yields the page's own bottom-face convention (+x left,
     * +y down).  A -pi/2 top family was measured 180 degrees off. */
    'iso-top': [Math.PI / 5, Math.PI / 4],
    'top': [Math.PI / 2 - 0.001, Math.PI / 2],
    'iso-bottom': [-Math.PI / 5, -Math.PI / 4],
    'bottom': [-Math.PI / 2 + 0.001, -Math.PI / 2],
  };
  const buttons = document.getElementById('views3d-live-buttons');
  const markActive = (sel, btn) => {
    buttons.querySelectorAll(sel).forEach((c) => c.classList.toggle('active', c === btn));
  };
  let bodiesOn = true;
  let shownGroup = null;                 // the merged (or raw) scene tree
  const setBodies = (on) => {
    bodiesOn = on;
    const g = shownGroup && shownGroup.getObjectByName('bodies');
    if (g) g.children.forEach(c=>c.visible=on);
    if(window.board3D)window.board3D.refreshVisibility();
    const t = buttons && buttons.querySelector('button[data-v3dshow="bodies"]');
    if (t) {
      t.setAttribute('aria-pressed', String(on));
      t.classList.toggle('active', on);
    }
  };
  if (buttons) {
    buttons.addEventListener('click', (e) => {
      const b = e.target.closest('button[data-v3dlive]');
      if (b && presets[b.dataset.v3dlive]) {
        place(presets[b.dataset.v3dlive][0], presets[b.dataset.v3dlive][1]);
        markActive('[data-v3dlive]', b);
        return;
      }
      const l = e.target.closest('button[data-v3dlight]');
      if (l && LIGHTS[l.dataset.v3dlight]) {
        applyLight(l.dataset.v3dlight);
        markActive('[data-v3dlight]', l);
        return;
      }
      const t = e.target.closest('button[data-v3dshow="bodies"]');
      if (t) setBodies(!bodiesOn);
    });
  }

  /* The engine's GLB carries one node per pad/polygon body; rendered as-is
   * that is tens of thousands of draw calls.  The geometry is static, so
   * flatten world transforms into the vertices and merge per material +
   * attribute signature.  Any merge failure keeps the unmerged scene. */
  /* The engine's GLB tags the FR4 core (and other neutral grays) as
   * metalness 1.0 -- under an environment map that turns the board into a
   * chrome slab and the blended green mask over it washes out white.
   * Near-neutral colours cannot be metal here (gold/copper pads ARE
   * metallic and stay), so reset them to dielectric for display only; the
   * bound GLB bytes are untouched. */
  const dielectrize = () => {
    scene.traverse((o) => {
      if (!o.isMesh || !o.material || !('metalness' in o.material)) return;
      const c = o.material.color;
      const chroma = Math.max(Math.abs(c.r - c.g), Math.abs(c.g - c.b), Math.abs(c.r - c.b));
      if (chroma < 0.12 && o.material.metalness > 0.5) {
        o.material.metalness = 0.05;
        o.material.roughness = Math.max(o.material.roughness, 0.8);
      }
    });
  };

  /* The exported GLB carries TWO translucent mask sheet materials on each
   * face: one green, one olive-khaki (the source design's appearance
   * heritage), khaki nearly opaque at 0.98 and winning the blend — the
   * engine renders the same stackup green, so the page's 3D evidences
   * disagreed.  For display, retint every large-area translucent, non-white
   * sheet material to the stackup green; silk ink stays white. */
  const tintMask = () => {
    scene.traverse((o) => {
      if (!o.isMesh || !o.material || !o.material.transparent) return;
      const c = o.material.color;
      if (c.r > 0.8 && c.g > 0.8 && c.b > 0.8) return;  // silkscreen ink
      if (!o.geometry.boundingBox) o.geometry.computeBoundingBox();
      const bb = o.geometry.boundingBox;
      const area = (bb.max.x - bb.min.x) * (bb.max.z - bb.min.z);
      if (area > 0.003) o.material.color.setRGB(0.033, 0.165, 0.085);  // >~55x55mm sheet
    });
  };

  /* Pin the transparent draw order.  The engine's silkscreen items sit
   * above the mask sheets, but three.js sorts transparent meshes per object
   * by view depth, and the full-face mask sheet's sorting origin can sit
   * nearer the camera than a silk item's, so the 0.83-coverage mask composites
   * over the silk and nearly erases it (measured 2026-10-30: the silk layer
   * renders complete when isolated, and is covered in the full scene --
   * tests/browser/probe_silk_iso.mjs).  Display-only: any flat translucent
   * white sheet is silk ink, any large translucent coloured sheet is mask;
   * mask renders before silk.  The bound GLB bytes are untouched.
   *
   * Legacy exports used the mask as their depth writer. Keep that behavior
   * for old evidence; enhanced models additionally have an opaque, watertight
   * substrate. X-ray explicitly disables depth writes and restores the exact
   * normal material settings when switched off. */
  const orderLayers = () => {
    scene.traverse((o) => {
      if (!o.isMesh || !o.material || !o.material.transparent) return;
      if (!o.geometry.boundingBox) o.geometry.computeBoundingBox();
      const bb = o.geometry.boundingBox;
      if (bb.max.y - bb.min.y > 0.0002) return;  // not a flat sheet
      const c = o.material.color;
      if (c.r > 0.9 && c.g > 0.9 && c.b > 0.9) {
        o.renderOrder = 2;                                    // silk ink
      } else if ((bb.max.x - bb.min.x) * (bb.max.z - bb.min.z) > 0.003) {
        o.renderOrder = 1;                                    // mask sheet
        o.material.depthWrite = true;                         // the board's occluder
      }
    });
  };

  /* Split component bodies from board layers, merged per group + material.
   * The board's layer sheets (mask, silk, pads, edge) are the only top-level
   * nodes reaching across the board: measured over the exported GLB, the six
   * layer nodes span >=80% of the board extent while the biggest component
   * tops out at 34% (a 32.5 mm connector on the 95 mm board) -- so the
   * >=80% test separates them with a wide margin.  Keeping the two groups
   * apart in the merged scene is what makes the components toggle one
   * `visible` flag; bucketing per group also prevents a shared material from
   * mixing a component body into the board's geometry. */
  const splitScene = (root) => {
    /* the glTF scene holds one root node whose children are the top-level
     * nodes (each placement instance, plus the board's layer sheets). */
    const root0 = root.children[0];
    if (!root0 || !root0.children) return null;
    let boardX = 0, boardZ = 0;
    root0.children.forEach((n) => {
      const bb = new THREE.Box3().setFromObject(n);
      boardX = Math.max(boardX, (bb.max.x - bb.min.x) * 1000);
      boardZ = Math.max(boardZ, (bb.max.z - bb.min.z) * 1000);
    });
    const isBoard = (n) => {
      if(familiesDoc?.refs)return !Object.prototype.hasOwnProperty.call(familiesDoc.refs,n.name);
      const bb = new THREE.Box3().setFromObject(n);
      return (bb.max.x - bb.min.x) * 1000 >= 0.8 * boardX
          || (bb.max.z - bb.min.z) * 1000 >= 0.8 * boardZ;
    };
    return {rootNode: root0, isBoard};
  };

  /* Preserve reference/package mesh groups for selection and either per-instance
   * or package-wide review rotations. Measured pivots arrive in BOARD3D_DATA. */
  const familiesDoc = (() => {
    try {
      const el = document.getElementById('views3d-families-data');
      return el ? JSON.parse(el.textContent) : null;
    } catch (e) { return null; }
  })();
  const kin = new Map();                 // family id -> [instance groups]
  const instanceMeshes = [];             // raycast targets

  const mergeStatic = (root) => {
    /* r147 (the pinned runtime) exposes mergeBufferGeometries; the
     * mergeGeometries name is an r151+ rename -- measured 2026-10-30: the
     * r147 call was missing, so the merge silently bailed and the viewer
     * rendered ~50k unmerged draw calls. Accept both names.  The merge is
     * split-aware: each component instance lands in its OWN group (named by
     * the GLB node's footprint reference) with the instance's child meshes
     * merged per material *relative to that node*; board layer sheets merge
     * into one `board` group as before.  Per-instance grouping is what
     * selection and kin-aware rotation need -- the earlier material-only
     * bucket across all instances destroyed every instance boundary (measured
     * 2026-10-31), and a highlight touching a shared material would light up
     * a hundred unrelated parts.
     *
     * Cost discipline, measured 2026-10-31: classifying PER MESH via
     * Box3.setFromObject on the top node is O(n^2) (every call re-walks the
     * subtree) and made the load minutes; the board set is computed ONCE and
     * membership is a Set lookup.  Indexed geometries stay indexed when the
     * whole bucket is indexed (merge handles shared index layout), no
     * non-indexed tripling; identity transforms skip the matrix multiply. */
    const mergeFn = THREE.BufferGeometryUtils
      && (THREE.BufferGeometryUtils.mergeGeometries
          || THREE.BufferGeometryUtils.mergeBufferGeometries);
    if (!mergeFn) return null;
    try {
      root.updateMatrixWorld(true);
      const split = splitScene(root);
      const boardSet = split ? new Set() : null;
      if (split) {
        split.rootNode.children.forEach((n) => { if (split.isBoard(n)) boardSet.add(n); });
      }
      scene.remove(root);
      let boardBuckets = new Map(),boardTarget=null;
      const IDENT = new THREE.Matrix4();
      const merged = new THREE.Group();
      const bodies = new THREE.Group(), board = new THREE.Group();
      bodies.name = 'bodies';
      board.name = 'board';
      merged.add(bodies, board);
      const finishBoard = () => {
        boardBuckets.forEach((b) => {
          const g = b.geoms.length === 1 ? b.geoms[0] : mergeFn(b.geoms, false);
          if (g) (boardTarget||board).add(new THREE.Mesh(g, b.material));
        });
      };
      const addBoardMesh = (o, key, g) => {
        if (!boardBuckets.has(key)) {
          boardBuckets.set(key, {material: o.material, geoms: []});
        }
        boardBuckets.get(key).geoms.push(g);
      };
      const addInstance = (top) => {
        const g0 = new THREE.Group();
        g0.name = top.name || 'body';
        g0.userData.family = familiesDoc && familiesDoc.refs
          ? (familiesDoc.refs[top.name] || null) : null;
        /* occurrence index among same-named groups: nine DNP footprints
         * share the literal reference "None" (measured), so pivot/origin
         * rows are lists per ref and are paired by appearance order --
         * the calibration residual referees that pairing. */
        const dup = (mergeStatic.dupCount = mergeStatic.dupCount || new Map());
        g0.userData.featureKind=top.userData.reviewFeature||null;
        g0.userData.occurrence = dup.get(g0.name) || 0;
        dup.set(g0.name, g0.userData.occurrence + 1);
        if (g0.userData.family) {
          if (!kin.has(g0.userData.family)) kin.set(g0.userData.family, []);
          kin.get(g0.userData.family).push(g0);
        }
        g0.userData.base = top.matrixWorld.clone();   // rotate rebuilds from this
        g0.matrixAutoUpdate = false;
        g0.matrix.copy(top.matrixWorld);
        const nodeInv = top.matrixWorld.clone().invert();
        const buckets = new Map();
        top.traverse((o) => {
          if (!o.isMesh || !o.geometry) return;
          const indexed = !!o.geometry.index;
          const rel = new THREE.Matrix4().multiplyMatrices(nodeInv, o.matrixWorld);
          const identity = rel.equals(IDENT);
          let g;
          if (indexed && identity) {
            g = o.geometry;               // merge in place; mergeFn offsets indices
          } else {
            g = o.geometry.index ? o.geometry.toNonIndexed() : o.geometry.clone();
            g.applyMatrix4(rel);
          }
          const key = o.material.uuid + '|' + (identity ? 'idx' : 'flat')
            + '|' + Object.keys(g.attributes).sort().join(',');
          if (!buckets.has(key)) buckets.set(key, {material: o.material, geoms: []});
          buckets.get(key).geoms.push(g);
        });
        buckets.forEach((b) => {
          const g = b.geoms.length === 1 ? b.geoms[0] : mergeFn(b.geoms, false);
          if (g) {
            const mesh = new THREE.Mesh(g, b.material);
            g0.add(mesh);
            instanceMeshes.push(mesh);
          }
        });
        bodies.add(g0);
      };
      if (!split) {           // unmergeable/degenerate scene: merge as one
        root.traverse((o) => { if (o.isMesh) addBoardBucket(o, boardBuckets, IDENT); });
        finishBoard();
      } else {
        split.rootNode.children.forEach((n) => {
          if (boardSet.has(n)) {
            boardBuckets=new Map();boardTarget=new THREE.Group();boardTarget.name=n.name;
            const bb=new THREE.Box3().setFromObject(n),mid=bb.getCenter(new THREE.Vector3());let material; n.traverse(o=>{if(o.isMesh&&!material)material=o.material;});
            const c=material?.color,white=c&&c.r>.8&&c.g>.8&&c.b>.8,flat=bb.max.y-bb.min.y<.0002;
            boardTarget.userData.role=n.userData.reviewRole||null;
            boardTarget.userData.label=n.userData.reviewRole==='substrate'?'Board body & hole walls':white?'Silkscreen · '+(mid.y>0?'top':'bottom'):material?.transparent?(flat?'Solder mask · '+(mid.y>0?'top':'bottom'):'Board surface & edges'):'Pads / board metal';
            board.add(boardTarget);n.traverse(o=>{if(o.isMesh)addBoardBucket(o,boardBuckets,IDENT);});finishBoard();
          } else addInstance(n);
        });
      }
      scene.add(merged);
      return merged;
    } catch (e) {
      scene.add(root);
      return null;
    }
  };
  /* world-space bucketing for the board's layer sheets (unchanged from the
   * pre-selection merge; the sheets have no instance identity to keep). */
  const addBoardBucket = (o, buckets, IDENT) => {
    const indexed = !!o.geometry.index;
    const identity = o.matrixWorld.equals(IDENT);
    let g;
    if (indexed && identity) {
      g = o.geometry;
    } else {
      g = o.geometry.index ? o.geometry.toNonIndexed() : o.geometry.clone();
      g.applyMatrix4(o.matrixWorld);
    }
    const key = o.material.uuid + '|' + (identity ? 'idx' : 'flat')
      + '|' + Object.keys(g.attributes).sort().join(',');
    if (!buckets.has(key)) buckets.set(key, {material: o.material, geoms: []});
    buckets.get(key).geoms.push(g);
  };

  let xray=false,xrayOpacity=.3;
  const baseMaterials=new Map();
  function setXray(on,opacity=xrayOpacity){
    xray=!!on;xrayOpacity=Math.max(.1,Math.min(.8,Number(opacity)||.3));
    for(const [material,original] of baseMaterials){material.opacity=xray?original.opacity*xrayOpacity:original.opacity;material.transparent=xray||original.transparent;material.depthWrite=xray?false:original.depthWrite;material.needsUpdate=true;}
    window.dispatchEvent(new Event('board3d-xray-changed'));
  }
  const bootViewer = (gltf) => {
    scene.add(gltf.scene);
    shownGroup = mergeStatic(gltf.scene) || gltf.scene;
    dielectrize();
    tintMask();
    orderLayers();
    shownGroup.traverse(o=>{if(o.isMesh&&!baseMaterials.has(o.material))baseMaterials.set(o.material,{opacity:o.material.opacity,transparent:o.material.transparent,depthWrite:o.material.depthWrite});});
    window.board3D = {renderer,controls,camera,scene,setXray,xrayState:()=>({enabled:xray,opacity:xrayOpacity}),select: selectRefs,ready:true,selectedRefs:[],groups:()=>shownGroup.getObjectByName('bodies')?.children||[],boardGroups:()=>shownGroup.getObjectByName('board')?.children||[],refreshVisibility:()=>{bodiesOn=window.board3D.groups().some(g=>g.visible);selectRefs(window.board3D.selectedRefs,false);window.dispatchEvent(new Event('board3d-visibility-changed'));},applyRotations};
    const box = new THREE.Box3().setFromObject(shownGroup);
    const size = box.getSize(new THREE.Vector3());
    center = box.getCenter(new THREE.Vector3());
    radius = Math.max(size.x, size.y, size.z, 0.001);
    modelBox = box.clone();
    key.position.set(center.x + radius * 0.2, center.y + radius * 2.4, center.z);
    key.target.position.copy(center);
    lamp.position.set(center.x - radius * 0.2, center.y - radius * 2.4, center.z);
    lamp.target.position.copy(center);
    camera.near = radius / 500;
    camera.far = radius * 20;
    camera.updateProjectionMatrix();
    /* Dusk is the standing light (measured preference, 2026-10-31); studio
     * and bright stay available on the buttons. */
    applyLight('dusk');
    if (buttons) markActive('[data-v3dlight]',
      buttons.querySelector('button[data-v3dlight="dusk"]'));
    place(presets['iso-top'][0], presets['iso-top'][1]);
    window.dispatchEvent(new Event("board3d-ready"));
  };

  const helpers=[];
  const status=document.getElementById('board3d-selection');
  function selectRefs(refs,focus=false,face='top') {
    for(const h of helpers){scene.remove(h);h.geometry.dispose();h.material.dispose();}helpers.length=0;
    const groups=shownGroup?.getObjectByName('bodies')?.children||[];
    const chosen=groups.filter(g=>g.visible&&refs.includes(g.name)),box=new THREE.Box3();chosen.forEach(g=>box.union(new THREE.Box3().setFromObject(g)));
    if(chosen.length){const h=new THREE.Box3Helper(box,0xffd479);scene.add(h);helpers.push(h);}
    const anchors=[];
    for(const ref of refs.filter(r=>!groups.some(g=>g.name===r))){
      const p=window.BOARD3D_DATA.rows.find(r=>r.reference===ref)?.footprint_pivot_glb;
      if(!Array.isArray(p)||p.length!==3||!p.every(Number.isFinite))continue;
      // A location marker, never a substitute component solid.
      const size=.001,vertices=[];for(let axis=0;axis<3;axis++){const a=[...p],b=[...p];a[axis]-=size;b[axis]+=size;vertices.push(...a,...b);}
      const geometry=new THREE.BufferGeometry();geometry.setAttribute('position',new THREE.Float32BufferAttribute(vertices,3));
      const marker=new THREE.LineSegments(geometry,new THREE.LineBasicMaterial({color:0xffd479,depthTest:false}));marker.userData.reviewSelectionAnchor=ref;marker.renderOrder=1000;scene.add(marker);helpers.push(marker);anchors.push(ref);box.expandByPoint(new THREE.Vector3(...p));
    }
    hasSelectionBounds=chosen.length>0||anchors.length>0;
    navigationAnchor=hasSelectionBounds?box.getCenter(new THREE.Vector3()):center.clone();
    retargetNavigation(navigationAnchor);
    const missing=refs.filter(r=>!groups.some(g=>g.name===r)),hidden=refs.filter(r=>groups.some(g=>g.name===r&&!g.visible));
    status.textContent=refs.length?refs.map(r=>{const row=window.BOARD3D_DATA.rows.find(c=>c.reference===r);return r+(row?' — '+row.value+' ('+row.quality+')'+(row.contact_screen==='review needed'?' — contact bounds need review':''):'');}).join('; ')+(missing.length?' | No rendered model: '+missing.join(', '):'')+(anchors.length?' | Origin marked: '+anchors.join(', '):'')+(hidden.length?' | Hidden model: '+hidden.join(', '):''):'Click a component, or select a finding in the list.';
    if(window.board3D)window.board3D.selectedRefs=[...refs];
    window.dispatchEvent(new CustomEvent('board3d-selection-changed',{detail:{references:[...refs]}}));
    if(focus&&hasSelectionBounds){framingOffset.identity();const target=box.getCenter(new THREE.Vector3()),size=box.getSize(new THREE.Vector3()),distance=Math.max(size.x,size.y,size.z,.004)*2;camera.up.set(0,1,0);camera.position.copy(target).add(new THREE.Vector3(1,face==='bottom'?-1:1,1).normalize().multiplyScalar(distance));controls.target.copy(target);camera.lookAt(target);controls.update();}
  }
  function applyRotations(corrections) {
    const rows=new Map(window.BOARD3D_DATA.rows.map(r=>[r.reference,r]));
    for(const g of window.board3D.groups()) {
      g.matrix.copy(g.userData.base);const row=rows.get(g.name);if(!row)continue;
      for(const scope of ['family','instance'])for(const correction of corrections) {
        if(correction.scope!==scope||correction.item!==(scope==='family'?row.family:row.reference))continue;
        const pivot=row[correction.pivot+'_pivot_glb'];if(!pivot||!Number.isFinite(correction.angle))continue;
        const theta=correction.angle*Math.PI/180*(row.side==='bottom'?-1:1);
        const transform=new THREE.Matrix4().makeTranslation(...pivot).multiply(new THREE.Matrix4().makeRotationY(theta)).multiply(new THREE.Matrix4().makeTranslation(...pivot.map(x=>-x)));
        g.matrix.premultiply(transform);
      }
      g.updateMatrixWorld(true);
    }
    selectRefs(window.board3D.selectedRefs,false);
  }
  const raycaster=new THREE.Raycaster(),ndc=new THREE.Vector2();let down=null;
  function pick(e,fit=false){
    if(!bodiesOn){window.dispatchEvent(new CustomEvent('board3d-picked',{detail:{reference:null}}));return}const b=renderer.domElement.getBoundingClientRect();
    ndc.set((e.clientX-b.left)/b.width*2-1,-(e.clientY-b.top)/b.height*2+1);raycaster.setFromCamera(ndc,camera);
    let hit=raycaster.intersectObjects(instanceMeshes.filter(m=>m.parent.visible),false)[0];
    if(hit&&!xray){const body=window.board3D.boardGroups().filter(g=>g.visible&&g.userData.role==='substrate');const block=raycaster.intersectObjects(body,true)[0];if(block&&block.distance<hit.distance-1e-7)hit=null;}
    const reference=hit?.object.parent?.userData.family?hit.object.parent.name:null;
    window.dispatchEvent(new CustomEvent('board3d-picked',{detail:{reference,fit,toggle:e.ctrlKey||e.metaKey}}));
  }
  renderer.domElement.addEventListener('pointerdown',e=>{down=[e.clientX,e.clientY]});
  renderer.domElement.addEventListener('pointerup',e=>{if(!down||e.button!==0||Math.hypot(e.clientX-down[0],e.clientY-down[1])>5){down=null;return}down=null;pick(e,false)});
  renderer.domElement.addEventListener('dblclick',e=>{if(e.button===0){e.preventDefault();pick(e,true)}});
  let building=false;
  async function loadModel(){
    if(building||window.board3D?.ready)return;building=true;window.dispatchEvent(new Event('board3d-load-start'));
    try{
      loadState('Loading 3D data…');const bytes=await window.board3DModel.load();
      loadState('3D data downloaded — parsing the model…');
      const gltf=await new Promise((resolve,reject)=>new THREE.GLTFLoader().parse(bytes,new URL('.',new URL(host.dataset.model,location.href)).href,resolve,reject));
      loadState('3D model downloaded — building the scene…');
      await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
      bootViewer(gltf);window.board3DModel.release();
      loadState('Drag freely to rotate; wheel to zoom; Ctrl + left-drag to pan. Click selects; double-click zooms.');setTimeout(()=>loading.remove(),6000);
    }catch(error){const message=error.message||String(error);loadState('3D model could not be loaded: '+message);window.dispatchEvent(new CustomEvent('board3d-load-error',{detail:message}));}
    finally{building=false;}
  }
  window.retryBoard3D=loadModel;loadModel();

  const resize = () => {
    const w = canvasHost.clientWidth, h = canvasHost.clientHeight;
    if (!w || !h) return;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();controls.handleResize();
    if(lastPreset&&presetPosition&&camera.position.distanceTo(presetPosition)<radius*1e-6)place(lastPreset[0],lastPreset[1]);
  };
  if (window.ResizeObserver) new ResizeObserver(resize).observe(canvasHost);
  window.addEventListener('resize', resize);
  resize();
  const animate = () => {
    requestAnimationFrame(animate);
    if(!host.hidden){controls.update();const normal=camera.position.clone().sub(controls.target).normalize().y;faceIndicator.textContent=normal>.12?'Viewing top':normal<-.12?'Viewing bottom':'Edge view';renderer.render(scene,camera);}
  };
  animate();
};
