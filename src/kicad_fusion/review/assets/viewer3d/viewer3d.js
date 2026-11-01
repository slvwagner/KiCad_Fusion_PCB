/* Interactive GLB viewer for the release review page.
 *
 * The model URL comes from the hash-bound literal link on the page
 * (data-model mirrors the <a download> href), so the rendered model is the
 * same byte the guard hash-checks.  The viewer only *displays* the bound
 * evidence; nothing here recomputes or alters it.  Runs on the vendored
 * r147 UMD runtime (see viewer3d/SOURCES.json): THREE, THREE.GLTFLoader,
 * THREE.OrbitControls.
 */
(function () {
  const host = document.getElementById('views3d-live');
  if (!host) return;
  const canvasHost = document.getElementById('views3d-canvas');
  const note = (text) => {
    const p = document.createElement('p');
    p.className = 'muted';
    p.textContent = 'Interactive 3D view unavailable: ' + text;
    canvasHost.appendChild(p);
  };
  if (!window.THREE || !THREE.GLTFLoader || !THREE.OrbitControls) {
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
  /* The model is ~26 MB and the render loop cannot start before its
   * geometry is flattened, so a bare 'Loading…' reads as a hang (measured
   * on the user's machine, 2026-10-31).  The status line carries the three
   * real phases: download percent (GLTFLoader progress events), scene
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
  const controls = new THREE.OrbitControls(camera, renderer.domElement);

  let center = new THREE.Vector3();
  let radius = 1;
  const place = (elev, azim) => {
    camera.position.set(
      center.x + radius * 2.2 * Math.cos(elev) * Math.cos(azim),
      center.y + radius * 2.2 * Math.sin(elev),
      center.z + radius * 2.2 * Math.cos(elev) * Math.sin(azim));
    controls.target.copy(center);
    controls.update();
  };
  const presets = {
    'iso-top': [Math.PI / 5, Math.PI / 4],
    'top': [Math.PI / 2 - 0.001, 0],
    'iso-bottom': [-Math.PI / 5, Math.PI / 4],
    'bottom': [-Math.PI / 2 + 0.001, 0],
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
    if (g) g.visible = on;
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
   * The mask sheet also becomes the board's depth writer (measured
   * 2026-10-31): the interactive export carries no opaque FR4 slab face --
   * the translucent mask sheet is the visible board surface -- so with
   * depthWrite off nothing occludes the *opposite face*, and each face
   * showed both silk layers (the opposite side's legend reads mirrored
   * through the board; probe_silk_attribution.mjs).  With the mask writing
   * depth, the far face's ink fails the depth test and each face displays
   * only its own silk, as a soldered board does.  Bodies are opaque and
   * draw first, so they still occlude via the depth buffer. */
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
      const bb = new THREE.Box3().setFromObject(n);
      return (bb.max.x - bb.min.x) * 1000 >= 0.8 * boardX
          || (bb.max.z - bb.min.z) * 1000 >= 0.8 * boardZ;
    };
    return {rootNode: root0, isBoard};
  };

  /* The reference -> family map, embedded by the page as a raw
   * {refs, board_pivots, board_origins} object (prepare.py unwraps the
   * sidecar's own envelope — measured 2026-10-31: the first serving bound
   * the envelope and the kin map stayed empty).  Rotating one instance
   * must rotate every instance of the same 3D model, and the model-map is
   * family-keyed, so kinship is by family id.  board_pivots/board_origins
   * are the pin-pair centre and the placed model origin per instance, in
   * BOARD millimetres; the viewer calibrates the board->GLB in-plane map
   * from the origins' correspondence with the GLB node positions, so the
   * preview pivot rests on measured bytes, never an axis convention. */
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
      const boardBuckets = new Map();
      const IDENT = new THREE.Matrix4();
      const merged = new THREE.Group();
      const bodies = new THREE.Group(), board = new THREE.Group();
      bodies.name = 'bodies';
      board.name = 'board';
      merged.add(bodies, board);
      const finishBoard = () => {
        boardBuckets.forEach((b) => {
          const g = b.geoms.length === 1 ? b.geoms[0] : mergeFn(b.geoms, false);
          if (!g) return;
          const mesh = new THREE.Mesh(g, b.material);
          mesh.userData.label = labelBucket(mesh);
          mesh.visible = true;
          board.add(mesh);
          boardGroupList.push(mesh);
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
          if (boardSet.has(n)) n.traverse((o) => {
            if (o.isMesh) addBoardBucket(o, boardBuckets, IDENT);
          });
          else addInstance(n);
        });
        finishBoard();
      }
      bodiesGroup = bodies;     // the board3D groups()/select() surface
      scene.add(merged);
      return merged;
    } catch (e) {
      scene.add(root);
      return null;
    }
  };
  /* Label a board bucket for the 3D visibility list, from what the merge
   * can honestly see (material + extent), never from a guessed layer name:
   * the export names its sheets nothing usable. */
  const labelBucket = (mesh) => {
    if (!mesh.material.transparent) return 'Opaque board surfaces';
    if (!mesh.geometry.boundingBox) mesh.geometry.computeBoundingBox();
    const bb = mesh.geometry.boundingBox;
    const area = (bb.max.x - bb.min.x) * (bb.max.z - bb.min.z);
    const c = mesh.material.color;
    if (c.r > 0.8 && c.g > 0.8 && c.b > 0.8) {
      return area > 0.003 ? 'Silkscreen ink' : 'Small silk items';
    }
    return area > 0.003 ? 'Solder-mask sheet' : 'Translucent film';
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

  const bootViewer = (gltf) => {
    scene.add(gltf.scene);
    shownGroup = mergeStatic(gltf.scene) || gltf.scene;
    dielectrize();
    tintMask();
    orderLayers();
    window.views3d = { scene, camera, shown: shownGroup, renderer, controls,
                       // selection + rotation handles for the tests
                       selectedRef: () => (selected ? selected.name : null),
                       familyDeg: familyDeg, instDeg: instDeg, kin: kin,
                       rotateSelected: rotateSelected, setSelection: setSelection,
                       familyOf: (ref) => {
                         const rootGrp = shownGroup.children[0];
                         if (!rootGrp || !rootGrp.children) return null;
                         const g0 = rootGrp.children.find((c) => c.name === ref);
                         return g0 ? g0.userData.family : null;
                       } };  // probe handle for tests
    calibratePivots();
    const box = new THREE.Box3().setFromObject(shownGroup);
    const size = box.getSize(new THREE.Vector3());
    center = box.getCenter(new THREE.Vector3());
    radius = Math.max(size.x, size.y, size.z, 0.001);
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
    board3D.ready = true;
    window.dispatchEvent(new Event('board3d-ready'));
  };

  /* ---- selection + model-rotation review --------------------
   * A wrong 3D orientation (the elco polarity, measured 2026-10-31) is a
   * design-intent defect, not a display one: it belongs in the family's
   * model-map rotate triple, which moves EVERY instance of the model when
   * the GLB is rebuilt.  The viewer previews exactly that.  The rotation
   * card and its save/reload/export surface are the adopted controller
   * (viewer3d/rotations.js); this file exposes the viewer half of the
   * window.board3D contract: selection sharing, the row-based preview
   * (degree rows, family first then instance correction, pads pivot or
   * footprint origin), x-ray and visibility groups.  Until a save lands,
   * an edit is viewer-only -- the page never implies otherwise. */
  let bodiesGroup = null, boardGroupList = [];
  const board3D = {
    ready: false,
    xray: {enabled: false, opacity: 0.3},
    /* refs: the 2D review's current selection (one reference when a single
     * component is chosen -- then the rotation card targets it).  A real
     * getter, not a function: the adopted controller reads
     * window.board3D.selectedRefs.length as an array (a function's .length
     * is its arity and silently disables the card -- measured). */
    get selectedRefs() { return selected ? [selected.name] : []; },
    applyRotations: (rows) => applyRotations(rows || []),
    select: (refs, focus = false, side = null) => selectRefs(refs, focus, side),
    refreshVisibility: () => orderLayers(),      // re-apply the layering rules
    groups: () => (bodiesGroup ? bodiesGroup.children : []),
    boardGroups: () => boardGroupList.slice(),
    xrayState: () => ({...board3D.xray}),
    setXray: (enabled, opacity) => setXray(enabled, opacity),
  };
  window.board3D = board3D;
  window.startBoard3D = () => {};               // this viewer starts eagerly
  window.retryBoard3D = () => { if (shared) shared.load().catch(() => {}); };

  /* Board->GLB in-plane calibration and the preview pivot.
   *
   * Measured 2026-10-31, after the reviewer found pins off the copper: the
   * engine's file `rotate` triple turns a model about the model ORIGIN --
   * but several stock models carry their origin off the pin pair (the
   * CP_Radial elco's origin sits ON LEAD 1, its own map calibration says
   * so), so an origin pivot walks the pins off their pads: exactly what the
   * reviewer saw.  The pivot a wrong orientation needs is the PIN-PAIR
   * CENTRE (pads stay put when the assembled part turns there).  The
   * pipeline emits both points per instance in board millimetres; this
   * calibration recovers the in-plane board->GLB map by least squares over
   * the origins' correspondence with the GLB node positions, so no axis
   * convention is trusted that the bytes have not confirmed.  A failed or
   * imprecise solve (`pivotCal.ok === false`) falls back per instance to
   * the model-origin pivot of the pre-fix behaviour. */
  /* Pick a ref's row by occurrence index (list values carry one row per
   * same-named instance, in board file order). */
  const pickRow = (v, i) => Array.isArray(v)
    ? (Array.isArray(v[0]) ? v[i] : v)      // list-per-ref vs raw [x, y]
    : v;
  const pickList = (v) => (Array.isArray(v) && Array.isArray(v[0])) ? v : (v == null ? [] : [v]);

  const calibratePivots = () => {
    const cal = {n: 0, maxResidualMm: null, ok: false};
    window.views3d.pivotCal = cal;
    if (!familiesDoc || !familiesDoc.board_origins) return;
    const seenOcc = new Map();
    const pairs = [];
    kin.forEach((list) => list.forEach((g0) => {
      const ref = g0.name;
      const occ = seenOcc.get(ref) || 0;
      seenOcc.set(ref, occ + 1);
      const o = pickRow(familiesDoc.board_origins[ref], occ);
      if (!o) return;
      pairs.push({g0, s: o, q: new THREE.Vector3().setFromMatrixPosition(g0.userData.base)});
    }));
    if (pairs.length < 3) return;
    let sx = 0, sz = 0, qx = 0, qz = 0;
    pairs.forEach((p) => { sx += p.s[0]; sz += p.s[1]; qx += p.q.x; qz += p.q.z; });
    sx /= pairs.length; sz /= pairs.length; qx /= pairs.length; qz /= pairs.length;
    let sxx = 0, sxz = 0, szz = 0, exdx = 0, exdz = 0, ezdx = 0, ezdz = 0;
    pairs.forEach((p) => {
      const dx = p.s[0] - sx, dz = p.s[1] - sz;
      const ex = p.q.x - qx, ez = p.q.z - qz;
      sxx += dx * dx; sxz += dx * dz; szz += dz * dz;
      exdx += ex * dx; exdz += ex * dz; ezdx += ez * dx; ezdz += ez * dz;
    });
    const det = sxx * szz - sxz * sxz;
    if (Math.abs(det) < 1e-9) return;
    // A = C G^{-1}, C = [[ex*dx, ex*dz], [ez*dx, ez*dz]] (rows: eq vs ds),
    // G = [[sxx, sxz], [sxz, szz]]: [a b; c d] mapping (bx, by) -> (wx, wz)
    const a = (exdx * szz - exdz * sxz) / det;
    const b = (exdz * sxx - exdx * sxz) / det;
    const c = (ezdx * szz - ezdz * sxz) / det;
    const d = (ezdz * sxx - ezdx * sxz) / det;
    const tx = qx - (a * sx + b * sz);
    const tz = qz - (c * sx + d * sz);
    let maxRes = 0;
    const pivSeen = new Map();
    pairs.forEach((p) => {
      const wx = a * p.s[0] + b * p.s[1] + tx;
      const wz = c * p.s[0] + d * p.s[1] + tz;
      maxRes = Math.max(maxRes,
        Math.hypot(wx - p.q.x, wz - p.q.z) * 1000);      // GLB units are metres
      const all = familiesDoc.board_pivots
        ? pickList(familiesDoc.board_pivots[p.g0.name]) : [];
      const occ = (pivSeen.get(p.g0.name) || 0);
      pivSeen.set(p.g0.name, occ + 1);
      const pv = all[occ];
      if (pv) {
        p.g0.userData.pivotWorld = new THREE.Vector3(
          a * pv[0] + b * pv[1] + tx, 0, c * pv[0] + d * pv[1] + tz);
      }
    });
    cal.n = pairs.length;
    cal.maxResidualMm = +maxRes.toFixed(3);
    cal.a = [a, b, c, d]; cal.t = [+tx.toFixed(4), +tz.toFixed(4)];
    cal.ok = maxRes < 0.5;     // a wrong rotation law lands metres off, not microns
  };

  /* Degrees about the board normal (CCW from the component side, the
   * controller's convention), held per family row and per instance
   * correction; the preview composes family first, then the instance row. */
  const familyDeg = new Map();     // family -> {deg, pivot}
  const instDeg = new Map();       // g0 group -> {deg, pivot}

  const pivotAt = (g0, pivot) => ((pivot === 'pads' && g0.userData.pivotWorld)
    ? g0.userData.pivotWorld
    : new THREE.Vector3().setFromMatrixPosition(g0.userData.base));

  const rotMat = (g0, deg, pivot) => {
    const p = pivotAt(g0, pivot);
    return new THREE.Matrix4()
      .makeTranslation(p.x, p.y, p.z)
      .multiply(new THREE.Matrix4().makeRotationY(deg * Math.PI / 180))
      .multiply(new THREE.Matrix4().makeTranslation(-p.x, -p.y, -p.z));
  };

  /* effective rows first reset the preview to the placed model, then apply
   * family rows (every instance of the family) and instance corrections;
   * world = R_instance ∘ R_family ∘ base (family first, then correction). */
  const applyRotations = (rows) => {
    familyDeg.clear();
    instDeg.clear();
    (rows || []).forEach((r) => {
      if (!r || !['family', 'instance'].includes(r.scope)
          || typeof r.item !== 'string' || !Number.isFinite(r.angle)) return;
      let deg = ((Number(r.angle) + 180) % 360 + 360) % 360 - 180;
      if (!deg) return;
      const pivot = r.pivot === 'footprint' ? 'footprint' : 'pads';
      if (r.scope === 'family') {
        if (kin.has(r.item)) familyDeg.set(r.item, {deg, pivot});
      } else if (bodiesGroup) {
        bodiesGroup.children.forEach((g0) => {
          if (g0.name === r.item) instDeg.set(g0, {deg, pivot});
        });
      }
    });
    applyPreviews();
  };

  const applyPreviews = () => {
    if (bodiesGroup) {
      bodiesGroup.children.forEach((g0) => {
        const fam = g0.userData.family;
        const frow = fam ? familyDeg.get(fam) : null;
        const irow = instDeg.get(g0);
        g0.matrix.copy(g0.userData.base);
        if (frow) g0.matrix.premultiply(rotMat(g0, frow.deg, frow.pivot));
        if (irow) g0.matrix.premultiply(rotMat(g0, irow.deg, irow.pivot));
        g0.updateMatrixWorld(true);
      });
    }
    if (selected) helper.box.setFromObject(selected);
  };

  const setSelection = (g0) => {
    selected = g0;
    if (!g0) {
      helper.visible = false;
      window.dispatchEvent(new Event('board3d-selection-changed'));
      return;
    }
    helper.box.setFromObject(g0);
    helper.visible = true;
    window.dispatchEvent(new Event('board3d-selection-changed'));
  };

  /* The 2D review drives the 3D highlight (and the reverse: a canvas pick
   * reports back as board3d-picked).  With exactly one selection the
   * rotation card targets it; several references highlight their union. */
  const selectRefs = (refs, focus = false, side = null) => {
    const list = (refs || [])
      .map((ref) => (bodiesGroup
        ? bodiesGroup.children.find((g0) => g0.name === ref) : null))
      .filter(Boolean);
    if (!list.length) {
      setSelection(null);
      return;
    }
    const box = new THREE.Box3();
    list.forEach((g0) => box.expandByObject(g0));
    helper.box.copy(box);
    helper.visible = true;
    selected = list.length === 1 ? list[0] : null;
    window.dispatchEvent(new Event('board3d-selection-changed'));
    if (focus && box) {
      const c = box.getCenter(new THREE.Vector3());
      controls.target.copy(c);
    }
  };

  /* X-ray: display-only transparency of the board's surfaces so the inside
   * of the board (pads, holes, masked copper) reads from outside.  Board
   * buckets may share one material object, so the state is restored from a
   * saved per-material snapshot, and bodies are left opaque. */
  const xraySaved = [];
  const setXray = (enabled, opacity) => {
    board3D.xray.enabled = !!enabled;
    board3D.xray.opacity = Math.max(0, Math.min(1, Number(opacity) || 0));
    if (enabled) {
      if (!xraySaved.length) {
        const seen = new Set();
        boardGroupList.forEach((m) => {
          if (seen.has(m.material.uuid)) return;
          seen.add(m.material.uuid);
          xraySaved.push({material: m.material, transparent: m.material.transparent,
                          opacity: m.material.opacity, depthWrite: m.material.depthWrite});
        });
      }
      xraySaved.forEach((s) => {
        s.material.transparent = true;
        s.material.opacity = board3D.xray.opacity;
        s.material.depthWrite = false;
      });
    } else {
      xraySaved.forEach((s) => {
        s.material.transparent = s.transparent;
        s.material.opacity = s.opacity;
        s.material.depthWrite = s.depthWrite;
      });
    }
    window.dispatchEvent(new Event('board3d-xray-changed'));
  };

  /* Pre-bind fallback: the adopted controller replaces it on board3d-ready. */
  const rotateSelected = () => {
    if (!selected) return;
    const fam = selected.userData.family;
    if (!fam || !kin.has(fam)) { setSelection(selected); return; }
    const row = familyDeg.get(fam);
    familyDeg.set(fam, {deg: normalise180((row?.deg || 0) + 90), pivot: row ? row.pivot : 'pads'});
    applyPreviews();
  };
  const normalise180 = (deg) => ((deg + 180) % 360 + 360) % 360 - 180;

  const raycaster = new THREE.Raycaster();
  const ndc = new THREE.Vector2();
  let selected = null;
  const helper = new THREE.Box3Helper(new THREE.Box3(), 0xffd479);
  helper.visible = false;
  scene.add(helper);
  /* the adopted controller owns R/Escape (in 3D mode); the viewer answers
   * its clear-selection event and reports picks back to the 2D review. */
  window.addEventListener('board3d-clear-selection', () => setSelection(null));
  let downXY = null;
  renderer.domElement.addEventListener('pointerdown', (e) => { downXY = [e.clientX, e.clientY]; });
  renderer.domElement.addEventListener('pointerup', (e) => {
    if (!downXY || e.button !== 0) { downXY = null; return; }
    const moved = Math.hypot(e.clientX - downXY[0], e.clientY - downXY[1]);
    downXY = null;
    if (moved > 5) return;                       // an orbit drag, not a pick
    const r0 = renderer.domElement.getBoundingClientRect();
    if (!r0.width || !r0.height) return;
    ndc.set(((e.clientX - r0.left) / r0.width) * 2 - 1,
            -((e.clientY - r0.top) / r0.height) * 2 + 1);
    raycaster.setFromCamera(ndc, camera);
    const hit = raycaster.intersectObjects(instanceMeshes, false)[0];
    let g0 = hit && hit.object ? hit.object.parent : null;
    if (g0 && g0.name === 'board') g0 = null;    // board layers are not selectable
    setSelection(g0);
    if (g0) dispatchEvent(new CustomEvent('board3d-picked', {detail: {reference: g0.name, fit: false}}));
  });

  // One shared download with low fetch priority (adopted loader): the model
  // loads in the background while the page paints and never re-fetches.
  const shared = typeof createBoard3DLoader === 'function'
    ? createBoard3DLoader(host.dataset.model, {}) : null;
  const fetchModel = (ok, fail, progress) => {
    if (shared) {
      shared.load().then((buffer) => {
        loadState('3D model downloaded — building the scene…');
        // parse() is synchronous; yield once so the status paints first.
        requestAnimationFrame(() => {
          try {
            new THREE.GLTFLoader().parse(buffer, '', ok, fail);
          } catch (err) {
            fail(err);
          }
        });
      }).catch((err) => fail(err));
      // surface the background fetch progress through the loader's state
      let active = true;
      const poll = setInterval(() => {
        if (!active) return clearInterval(poll);
        const s = shared.state();
        if (s.phase === 'error') {
          active = false;
          return;
        }
        if (s.phase === 'loading' && s.total) {
          const pct = Math.round((s.loaded / s.total) * 100);
          loadState('Loading 3D model (background)… ' + pct + '% ('
            + (s.loaded / 1048576).toFixed(1) + ' of '
            + (s.total / 1048576).toFixed(1) + ' MB)');
        }
      }, 400);
      setTimeout(() => clearInterval(poll), 120000);
      return;
    }
    new THREE.GLTFLoader().load(host.dataset.model, ok, progress, fail);
  };
  fetchModel((gltf) => {
    loadState('3D model downloaded — building the scene…');
    // yield once so the status paints before the synchronous merge pass
    requestAnimationFrame(() => {
      try {
        bootViewer(gltf);
        loadState('3D model loaded. Drag to rotate, wheel to zoom, right-drag to pan.');
        setTimeout(() => loading.remove(), 6000);
      } catch (err) {
        loadState('3D model could not be built: ' + ((err && err.message) || err));
      }
    });
  }, (err) => {
    loadState('');
    note('the model could not be fetched (' + ((err && err.message) || 'network') +
      '). Open this page through the review server, or download the GLB link above.');
  }, null);

  const resize = () => {
    const w = canvasHost.clientWidth, h = canvasHost.clientHeight;
    if (!w || !h) return;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  };
  if (window.ResizeObserver) new ResizeObserver(resize).observe(canvasHost);
  window.addEventListener('resize', resize);
  resize();
  const animate = () => {
    requestAnimationFrame(animate);
    controls.update();
    renderer.render(scene, camera);
  };
  animate();
})();
