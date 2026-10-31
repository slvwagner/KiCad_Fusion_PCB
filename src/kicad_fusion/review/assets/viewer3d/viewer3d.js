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

  const mergeStatic = (root) => {
    /* r147 (the pinned runtime) exposes mergeBufferGeometries; the
     * mergeGeometries name is an r151+ rename -- measured 2026-10-30: the
     * r147 call was missing, so the merge silently bailed and the viewer
     * rendered ~50k unmerged draw calls. Accept both names.  The merge is
     * split-aware: nodes bucket per (body|board) group + material, landing
     * in two sub-groups so the components toggle stays one flag.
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
      const buckets = new Map();
      const IDENT = new THREE.Matrix4();
      root.traverse((o) => {
        if (!o.isMesh || !o.geometry) return;
        let top = o, group = 'body';
        if (split) {
          while (top.parent && top.parent !== split.rootNode) top = top.parent;
          group = boardSet.has(top) ? 'board' : 'body';
        }
        const indexed = !!o.geometry.index;
        const identity = o.matrixWorld.equals(IDENT);
        let g;
        if (indexed && identity) {
          g = o.geometry;                 // merge in place; mergeFn offsets indices
        } else {
          g = o.geometry.index ? o.geometry.toNonIndexed() : o.geometry.clone();
          g.applyMatrix4(o.matrixWorld);
        }
        const key = group + '|' + o.material.uuid + '|'
          + ((indexed && identity) ? 'idx' : 'flat')
          + '|' + Object.keys(g.attributes).sort().join(',');
        if (!buckets.has(key)) buckets.set(key, {material: o.material, group, geoms: []});
        buckets.get(key).geoms.push(g);
      });
      const merged = new THREE.Group();
      const bodies = new THREE.Group(), board = new THREE.Group();
      bodies.name = 'bodies';
      board.name = 'board';
      merged.add(bodies, board);
      buckets.forEach((b) => {
        const g = b.geoms.length === 1 ? b.geoms[0]
          : mergeFn(b.geoms, false);
        if (g) (b.group === 'body' ? bodies : board).add(new THREE.Mesh(g, b.material));
      });
      scene.add(merged);
      return merged;
    } catch (e) {
      scene.add(root);
      return null;
    }
  };

  const bootViewer = (gltf) => {
    scene.add(gltf.scene);
    shownGroup = mergeStatic(gltf.scene) || gltf.scene;
    dielectrize();
    tintMask();
    orderLayers();
    window.views3d = { scene, camera, shown: shownGroup, renderer, controls };  // probe handle for tests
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
  };

  new THREE.GLTFLoader().load(host.dataset.model, (gltf) => {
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
  }, (xhr) => {
    if (xhr.total) {
      const pct = Math.round((xhr.loaded / xhr.total) * 100);
      loadState('Loading 3D model… ' + pct + '% ('
        + (xhr.loaded / 1048576).toFixed(1) + ' of '
        + (xhr.total / 1048576).toFixed(1) + ' MB)');
    } else {
      loadState('Loading 3D model… ' + (xhr.loaded / 1048576).toFixed(1) + ' MB');
    }
  }, (err) => {
    loadState('');
    note('the model could not be fetched (' + ((err && err.message) || 'network') +
      '). Open this page through the review server, or download the GLB link above.');
  });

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
