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
  const loading = document.createElement('p');
  loading.className = 'muted';
  loading.style.position = 'absolute';
  loading.style.top = '8px';
  loading.style.left = '12px';
  loading.textContent = 'Loading 3D model…';
  canvasHost.appendChild(loading);

  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x0b1117);
  scene.add(new THREE.AmbientLight(0xffffff, 0.6));
  const key = new THREE.DirectionalLight(0xffffff, 0.9);
  key.position.set(1, 2, 3);
  scene.add(key);
  const fill = new THREE.DirectionalLight(0xffffff, 0.45);
  fill.position.set(-2, -1, -3);
  scene.add(fill);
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
  if (buttons) {
    buttons.addEventListener('click', (e) => {
      const b = e.target.closest('button[data-v3dlive]');
      if (!b || !presets[b.dataset.v3dlive]) return;
      place(presets[b.dataset.v3dlive][0], presets[b.dataset.v3dlive][1]);
    });
  }

  /* The engine's GLB carries one node per pad/polygon body; rendered as-is
   * that is tens of thousands of draw calls.  The geometry is static, so
   * flatten world transforms into the vertices and merge per material +
   * attribute signature.  Any merge failure keeps the unmerged scene. */
  const mergeStatic = (root) => {
    if (!THREE.BufferGeometryUtils || !THREE.BufferGeometryUtils.mergeGeometries) return null;
    try {
      root.updateMatrixWorld(true);
      scene.remove(root);
      const buckets = new Map();
      root.traverse((o) => {
        if (!o.isMesh || !o.geometry) return;
        const g = o.geometry.index ? o.geometry.toNonIndexed() : o.geometry.clone();
        g.applyMatrix4(o.matrixWorld);
        const key = o.material.uuid + '|' + Object.keys(g.attributes).sort().join(',');
        if (!buckets.has(key)) buckets.set(key, { material: o.material, geoms: [] });
        buckets.get(key).geoms.push(g);
      });
      const merged = new THREE.Group();
      buckets.forEach((b) => {
        const g = b.geoms.length === 1 ? b.geoms[0]
          : THREE.BufferGeometryUtils.mergeGeometries(b.geoms, false);
        if (g) merged.add(new THREE.Mesh(g, b.material));
      });
      scene.add(merged);
      return merged;
    } catch (e) {
      scene.add(root);
      return null;
    }
  };

  new THREE.GLTFLoader().load(host.dataset.model, (gltf) => {
    loading.remove();
    scene.add(gltf.scene);
    const shown = mergeStatic(gltf.scene) || gltf.scene;
    const box = new THREE.Box3().setFromObject(shown);
    const size = box.getSize(new THREE.Vector3());
    center = box.getCenter(new THREE.Vector3());
    radius = Math.max(size.x, size.y, size.z, 0.001);
    camera.near = radius / 500;
    camera.far = radius * 20;
    camera.updateProjectionMatrix();
    place(presets['iso-top'][0], presets['iso-top'][1]);
  }, undefined, (err) => {
    loading.textContent = '';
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
