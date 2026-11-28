// Shared whittle scene: GLB loading, per-mode materials (painted / clay / wire / silhouette), lights, ground, cameras.
import * as THREE from 'three';
import { GLTFLoader } from './jsm/loaders/GLTFLoader.js';
import { RoomEnvironment } from './jsm/environments/RoomEnvironment.js';

export { THREE };

const FLAG_THIN = new THREE.Color(1.0, 0.45, 0.05);
const FLAG_LOOSE = new THREE.Color(0.95, 0.1, 0.85);

export async function loadGlb(url) {
  const g = await new GLTFLoader().loadAsync(url);
  let model = null, outline = null;
  g.scene.traverse(o => {
    if (o.isMesh && o.name === 'model') model = o;
    if (o.isMesh && o.name === 'outline') outline = o;
  });
  if (!model) g.scene.traverse(o => { if (o.isMesh && !model) model = o; });
  return { root: g.scene, model, outline, extras: (g.parser.json.extras || {}), animations: g.animations || [] };
}

function toonGradient() {
  const d = new Uint8Array([70, 70, 70, 255, 150, 150, 150, 255, 235, 235, 235, 255]);
  const t = new THREE.DataTexture(d, 3, 1, THREE.RGBAFormat);
  t.minFilter = t.magFilter = THREE.NearestFilter;
  t.needsUpdate = true;
  return t;
}

// extra: {flags: [0/1/2 per vertex], ao: [0..1]} (draft builds deliver vertex AO here)
export function setupModes(y, extra) {
  const m = y.model;
  const orig = m.material;
  const toon = !!y.extras.toon;
  const n = m.geometry.attributes.position.count;
  const ao = extra && extra.ao && extra.ao.length === n ? extra.ao : null;
  const flags = extra && extra.flags && extra.flags.length === n ? extra.flags : null;
  const vc = m.geometry.attributes.color;
  // rigged model: every mode mesh is a SkinnedMesh bound to the same skeleton
  const skinned = !!m.isSkinnedMesh;
  const makeMesh = (geo, mat, source = m) => {
    if (!skinned) return new THREE.Mesh(geo, mat);
    const o = new THREE.SkinnedMesh(geo, mat);
    o.bind(source.skeleton, source.bindMatrix);
    o.frustumCulled = false;
    return o;
  };

  // painted: in draft, vertex colour x AO
  const gP = m.geometry.clone();
  if (vc && ao && !y.extras.tone) {
    const c = new Float32Array(n * 4);
    for (let i = 0; i < n; i++) {
      for (let k = 0; k < 3; k++) c[i * 4 + k] = vc.getComponent(i, k) * (0.35 + 0.65 * ao[i]);
      c[i * 4 + 3] = 1;
    }
    gP.setAttribute('color', new THREE.BufferAttribute(c, 4));
  }
  let paintedMat;
  if (toon) {
    paintedMat = new THREE.MeshToonMaterial({
      color: 0xffffff, map: orig.map || null, normalMap: orig.normalMap || null,
      vertexColors: !!vc, gradientMap: toonGradient(),
    });
    if (orig.normalMap) paintedMat.normalScale.set(0.6, 0.6);
  } else {
    paintedMat = orig.clone();
    paintedMat.envMapIntensity = 0.7;
  }
  const painted = makeMesh(gP, paintedMat);

  // clay: grey, normal + AO maps, warning colours
  const gC = m.geometry.clone();
  const c = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) {
    let col = new THREE.Color(1, 1, 1);
    const a = ao ? (0.3 + 0.7 * ao[i]) : 1;
    if (flags && flags[i] === 1) col = FLAG_THIN.clone();
    if (flags && flags[i] === 2) col = FLAG_LOOSE.clone();
    c[i * 3] = col.r * a; c[i * 3 + 1] = col.g * a; c[i * 3 + 2] = col.b * a;
  }
  gC.setAttribute('color', new THREE.BufferAttribute(c, 3));
  const clayMat = new THREE.MeshStandardMaterial({
    color: 0xc4c1bb, roughness: 0.62, metalness: 0.0, vertexColors: true,
    normalMap: orig.normalMap || null, aoMap: orig.aoMap || null, aoMapIntensity: 1.0, envMapIntensity: 0.45,
  });
  const clay = makeMesh(gC, clayMat);

  const silhouette = makeMesh(m.geometry, new THREE.MeshBasicMaterial({ color: 0x000000 }));
  const wire = makeMesh(m.geometry, new THREE.MeshBasicMaterial({ color: 0x1b4f8a, wireframe: true, transparent: true, opacity: 0.55 }));
  const wireBase = makeMesh(m.geometry, new THREE.MeshStandardMaterial({ color: 0xe8e6e2, roughness: 0.8, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 }));

  for (const o of [painted, clay, silhouette, wire, wireBase]) { o.castShadow = true; o.receiveShadow = true; }
  silhouette.castShadow = false; wire.castShadow = false;

  const group = new THREE.Group();
  const modes = {
    painted: [painted], clay: [clay], silhouette: [silhouette], wire: [wireBase, wire],
  };
  if (y.outline) {
    const ol = makeMesh(y.outline.geometry, new THREE.MeshBasicMaterial({ color: y.outline.material.color }), y.outline.isSkinnedMesh ? y.outline : m);
    modes.painted.push(ol);
  }
  for (const k in modes) for (const o of modes[k]) { o.visible = false; group.add(o); }
  group.userData.modes = modes;
  group.userData.mode = (name) => {
    for (const k in modes) for (const o of modes[k]) o.visible = (k === name);
  };
  if (skinned) {
    // bones must live in the scene graph (so matrixWorld updates); the original meshes stay hidden
    y.root.traverse(o => { if (o.isMesh) o.visible = false; });
    group.add(y.root);
    group.userData.root = y.root;
    group.userData.skeleton = m.skeleton;
    group.userData.rest = m.skeleton.bones.map(b => [b, b.position.clone(), b.quaternion.clone(), b.scale.clone()]);
    group.userData.updatePose = () => {
      group.updateMatrixWorld(true);
      m.skeleton.update();
      if (y.outline && y.outline.skeleton && y.outline.skeleton !== m.skeleton) y.outline.skeleton.update();
    };
    group.userData.updatePose();
  }
  return group;
}

export function setupScene(renderer) {
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  const scene = new THREE.Scene();
  // metal surfaces need an environment to reflect; without one metal renders black
  const pm = new THREE.PMREMGenerator(renderer);
  scene.environment = pm.fromScene(new RoomEnvironment(renderer), 0.04).texture;
  const hemi = new THREE.HemisphereLight(0xf4f1ea, 0x6a645c, 1.1);
  scene.add(hemi);
  const key = new THREE.DirectionalLight(0xffffff, 2.0);
  key.castShadow = true;
  key.shadow.mapSize.set(2048, 2048);
  key.shadow.bias = -0.0004;
  key.shadow.normalBias = 0.02;
  scene.add(key); scene.add(key.target);
  const rim = new THREE.DirectionalLight(0xdfe8ff, 1.1);
  scene.add(rim); scene.add(rim.target);
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.ShadowMaterial({ opacity: 0.22 }));
  ground.rotation.x = -Math.PI / 2;
  ground.receiveShadow = true;
  scene.add(ground);
  return { scene, key, rim, hemi, ground };
}

// place lights / ground / shadow camera around a bounding box
export function frame(s, box) {
  const c = box.getCenter(new THREE.Vector3());
  const r = box.getSize(new THREE.Vector3()).length() * 0.5;
  s.ground.position.set(c.x, box.min.y - r * 0.002, c.z);
  s.ground.scale.setScalar(r * 8);
  const sc = s.key.shadow.camera;
  sc.left = -r * 1.3; sc.right = r * 1.3; sc.top = r * 1.3; sc.bottom = -r * 1.3;
  sc.near = r * 0.1; sc.far = r * 8;
  sc.updateProjectionMatrix();
  return { c, r };
}

// azimuth: 0 = front (looking from +Z), +90 = from the model's right side (+X)
export function viewFrom(s, cam, center, r, azimuth, elevation) {
  const a = THREE.MathUtils.degToRad(azimuth), e = THREE.MathUtils.degToRad(elevation);
  const dir = new THREE.Vector3(Math.sin(a) * Math.cos(e), Math.sin(e), Math.cos(a) * Math.cos(e));
  cam.position.copy(center).addScaledVector(dir, r * 4);
  cam.up.set(0, 1, 0);
  cam.lookAt(center);
  cam.updateMatrixWorld();
  // key light from the camera's upper-left-front, rim light from the opposite side
  const right = new THREE.Vector3().setFromMatrixColumn(cam.matrixWorld, 0);
  const keyDir = dir.clone().multiplyScalar(0.8).addScaledVector(right, -0.75).add(new THREE.Vector3(0, 1.1, 0)).normalize();
  s.key.position.copy(center).addScaledVector(keyDir, r * 4);
  s.key.target.position.copy(center);
  const rimDir = dir.clone().multiplyScalar(-1).addScaledVector(right, 0.6).add(new THREE.Vector3(0, 0.5, 0)).normalize();
  s.rim.position.copy(center).addScaledVector(rimDir, r * 4);
  s.rim.target.position.copy(center);
}
