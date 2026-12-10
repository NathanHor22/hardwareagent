import * as THREE from "three";
import {OrbitControls} from "three/addons/controls/OrbitControls.js";
import {RoomEnvironment} from "three/addons/environments/RoomEnvironment.js";
import {RoundedBoxGeometry} from "three/addons/geometries/RoundedBoxGeometry.js";
import {STLExporter} from "three/addons/exporters/STLExporter.js";
const SPEC = __SPEC__;
const EMBED = __EMBED__;
const D2R = Math.PI/180;
const app = document.getElementById("app"), stage = document.getElementById("stage"), labels = document.getElementById("labels");
const themeQuery = matchMedia("(prefers-color-scheme: dark)");
const root = document.documentElement;
const lighting = {
  light:{exposure:1.08, environment:1.15, ambient:1.18, floor:0xb8c9da, grid:0x738ca4, gridOpacity:.27, fade:.82},
  dark:{exposure:1.27, environment:1.45, ambient:1.55, floor:0x4b596a, grid:0x94a9c0, gridOpacity:.24, fade:.90}
};
function guideTheme() {
  return root.dataset.theme || document.body.dataset.theme || (themeQuery.matches ? "dark" : "light");
}
let theme = lighting[guideTheme()] || lighting.light;
const renderer = new THREE.WebGLRenderer({antialias:true, alpha:true, preserveDrawingBuffer:true});
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
stage.appendChild(renderer.domElement);
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(40, 1, .08, 6000);
const kitCamera = new THREE.OrthographicCamera(0, 1, 0, -1, .1, 2400);
kitCamera.position.z = 900;
const controls = new OrbitControls(camera, renderer.domElement); controls.enableDamping = true;
const pmrem = new THREE.PMREMGenerator(renderer);
const studio = new RoomEnvironment();
const environment = pmrem.fromScene(studio, .025);
scene.environment = environment.texture;
studio.dispose();
pmrem.dispose();
const ambient = new THREE.HemisphereLight(0xf7faff, 0xb4ab9b, 1.1);
scene.add(ambient);
const sun = new THREE.DirectionalLight(0xfff5e8, 2.15);
sun.castShadow = true;
sun.shadow.mapSize.set(1024, 1024);
sun.shadow.bias = -.00015;
sun.shadow.radius = 2.5;
scene.add(sun, sun.target);
const fill = new THREE.DirectionalLight(0xe1edff, .82);
fill.position.set(-65, 45, -90);
scene.add(fill);
const faceLight = new THREE.DirectionalLight(0xe8f1ff, .95);
faceLight.position.set(-45, 38, 90);
scene.add(faceLight);
const under = new THREE.DirectionalLight(0xfff6e7, 1.85);
under.position.set(-30, -90, 38);
scene.add(under);
const floorY = SPEC.floor ?? -12;
const grid = new THREE.GridHelper(400, 20);
grid.position.y = floorY;
grid.material.vertexColors = false;
grid.material.transparent = true;
grid.material.depthWrite = false;
grid.material.toneMapped = false;
scene.add(grid);
const bench = new THREE.Mesh(new THREE.PlaneGeometry(2400, 2400),
  new THREE.MeshBasicMaterial({transparent:true, opacity:.23, depthWrite:false, toneMapped:false}));
bench.rotation.x = -Math.PI / 2;
bench.position.y = floorY - .02;
bench.renderOrder = -3;
scene.add(bench);
const floor = new THREE.Mesh(new THREE.PlaneGeometry(2400, 2400), new THREE.ShadowMaterial({opacity:.15, depthWrite:false}));
floor.rotation.x = -Math.PI / 2;
floor.position.y = floorY + .014;
floor.receiveShadow = true;
floor.renderOrder = -2;
scene.add(floor);
const contactCanvas = document.createElement("canvas");
contactCanvas.width = contactCanvas.height = 64;
const contactCtx = contactCanvas.getContext("2d");
const shadowGradient = contactCtx.createRadialGradient(32, 32, 1, 32, 32, 32);
shadowGradient.addColorStop(0, "rgba(22,37,59,.24)");
shadowGradient.addColorStop(.5, "rgba(22,37,59,.10)");
shadowGradient.addColorStop(1, "rgba(22,37,59,0)");
contactCtx.fillStyle = shadowGradient;
contactCtx.fillRect(0, 0, 64, 64);
const contactMap = new THREE.CanvasTexture(contactCanvas);
const contacts = new THREE.Group();
scene.add(contacts);

function mat(color, extra={}) {
  return new THREE.MeshPhysicalMaterial({color:color || "#8c959f", roughness:.55, metalness:.15,
    envMapIntensity:theme.environment, ...extra});
}
function applyTheme() {
  const name = guideTheme() === "dark" ? "dark" : "light";
  root.dataset.guideTheme = name;
  theme = lighting[name];
  renderer.toneMappingExposure = theme.exposure;
  ambient.intensity = theme.ambient;
  bench.material.color.setHex(theme.floor);
  grid.material.color.setHex(theme.grid);
  grid.material.opacity = theme.gridOpacity;
  for (const {obj, opacity} of Object.values(parts)) {
    obj.traverse(o => {
      for (const m of eachMaterial(o)) if (m.isMeshPhysicalMaterial) m.envMapIntensity = theme.environment;
    });
    if (opacity !== undefined && !SPEC.steps[step]?.kit && !anim.some(a => a.obj === obj && a.reveal)) {
      setOpacity(obj, faded(opacity));
    }
  }
}
const presets = {
  soldermask_green:["#154828", .15, .51], soldermask_black:["#25272c", .12, .55],
  soldermask_blue:["#234581", .17, .5], soldermask_red:["#8b2634", .17, .5], soldermask_purple:["#5d3975", .18, .51],
  fr4_edge:["#756657", .03, .77], gold:["#dbac4e", .72, .31], tin:["#aeb8c1", .77, .34],
  steel:["#a4b1c0", .82, .25], steel_brushed:["#b6bec7", .76, .35], aluminium:["#9faaba", .68, .35],
  copper:["#c77950", .69, .33], plastic_black:["#252832", .03, .52], plastic_white:["#e7e4d9", .02, .51],
  plastic_grey:["#646c76", .06, .53], rubber:["#242730", .01, .86], glass:["#78a7d2", .18, .08, .43, .94],
  glass_coated:["#a575dc", .54, .13, .53, .85], oled_glass:["#26313e", .35, .27, 1, .75],
  oled_active:["#26394f", .37, .24, 1, .82], pla_red:["#d24843", .06, .52], pla_grey:["#88919b", .03, .58],
  pla_white:["#e4e4e1", .03, .56], pla_black:["#292727", .05, .57], pla_purple:["#ba79e0", .03, .37],
  kapton:["#b77431", .12, .46, 1, .3]
};
function pieceMaterial(value) {
  if (typeof value === "object") {
    const {color, alpha=1, metal=.05, rough=.52, clearcoat=0} = value;
    return mat(color, {opacity:alpha, transparent:alpha < 1, depthWrite:alpha === 1, metalness:metal,
      roughness:rough, clearcoat, clearcoatRoughness:.24});
  }
  const [color, metalness, roughness, alpha=1, clearcoat=0] = presets[value] ||
    [value?.startsWith("wire_") ? "#" + value.slice(5).replace(/^#/, "") : "#8c959f", .08, .5];
  return mat(color, {metalness, roughness, opacity:alpha, transparent:alpha < 1, depthWrite:alpha === 1,
    clearcoat, clearcoatRoughness:.22});
}
function cyl(r, h, color, seg=32) { return new THREE.Mesh(new THREE.CylinderGeometry(r, r, h, seg), mat(color)); }
function boxm(s, color) { return new THREE.Mesh(new THREE.BoxGeometry(s[0], s[1], s[2]), mat(color)); }
function textSprite(text, color="#1f2328", px=48) {
  const c = document.createElement("canvas"), g = c.getContext("2d"); g.font = `bold ${px}px Segoe UI, sans-serif`;
  c.width = Math.ceil(g.measureText(text).width)+16; c.height = px+16; g.font = `bold ${px}px Segoe UI, sans-serif`;
  g.fillStyle = color; g.textBaseline = "middle"; g.fillText(text, 8, c.height/2);
  const s = new THREE.Sprite(new THREE.SpriteMaterial({map:new THREE.CanvasTexture(c), transparent:true, depthTest:false}));
  s.scale.set(c.width/c.height*4, 4, 1); return s;
}
function outline(points, Shape = THREE.Shape) {
  const shape = new Shape(points.map(p => new THREE.Vector2(...p)));
  shape.closePath();
  return shape;
}
function canvasTexture(canvas) {
  const map = new THREE.CanvasTexture(canvas);
  map.colorSpace = THREE.SRGBColorSpace;
  map.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy());
  return map;
}
function faceMaterial(texture, mask) {
  const {size_mm:[w, h], origin_mm:[x, y], ops} = texture;
  const scale = Math.min(90, 1536 / Math.max(w, h));
  const color = document.createElement("canvas"), finish = document.createElement("canvas");
  color.width = finish.width = Math.ceil(w * scale);
  color.height = finish.height = Math.ceil(h * scale);
  const ctx = color.getContext("2d"), pbr = finish.getContext("2d");
  const palette = {copper:"#353739", mask:"#42403a", silk:"#e5e3d9", pad:"#d2a751", hole:"#292728"};
  for (const [c, base] of [[ctx, presets[mask]?.[0] || "#25272c"], [pbr, "#006c24"]]) {
    c.fillStyle = base;
    c.fillRect(0, 0, color.width, color.height);
    c.setTransform(color.width / w, 0, 0, -color.height / h,
      -x * color.width / w, (y + h) * color.height / h);
    c.lineJoin = c.lineCap = "round";
    for (const op of ops) {
      if (c === pbr && op.layer !== "pad") continue;
      c.fillStyle = c.strokeStyle = c === pbr ? "#004bdc" : op.color || palette[op.layer];
      if (op.op === "rect") {
        c.fillRect(...op.at, ...op.size);
      } else if (op.op === "text") {
        c.save();
        c.translate(...op.at);
        c.rotate((op.angle || 0) * D2R);
        c.scale(op.mirror ? -1 : 1, -1);
        c.font = `bold ${op.size * 1.26}px "Segoe UI", sans-serif`;
        c.textAlign = op.align || "center";
        c.textBaseline = op.baseline || "middle";
        op.text.split("\n").forEach((text, i) => c.fillText(text, 0, i * op.size * 1.3));
        c.restore();
      } else {
        c.beginPath();
        if (op.op === "circle") c.arc(...op.at, op.r, 0, 2 * Math.PI);
        else {
          c.moveTo(...op.points[0]);
          for (const p of op.points.slice(1)) c.lineTo(...p);
          if (op.op === "poly") c.closePath();
        }
        if (op.width) { c.lineWidth = op.width; c.stroke(); }
        else c.fill();
      }
    }
  }
  const finishMap = new THREE.CanvasTexture(finish);
  finishMap.anisotropy = Math.min(8, renderer.capabilities.getMaxAnisotropy());
  return mat("#ffffff", {map:canvasTexture(color), metalnessMap:finishMap, roughnessMap:finishMap,
    metalness:1, roughness:1, clearcoat:.22, clearcoatRoughness:.38, side:THREE.FrontSide});
}
function extruded(p, textures) {
  const shape = outline(p.outline);
  for (const points of p.holes || []) shape.holes.push(outline(points, THREE.Path));
  for (const [x, y, r] of p.circles || []) {
    const circle = new THREE.Path();
    circle.absarc(x, y, r, 0, 2 * Math.PI, true);
    shape.holes.push(circle);
  }
  const bevel = p.bevel || 0;
  const geo = new THREE.ExtrudeGeometry(shape, {depth:p.depth, bevelEnabled:bevel > 0,
    bevelThickness:bevel, bevelSize:bevel, bevelSegments:2, curveSegments:16});
  if (!textures.length) return new THREE.Mesh(geo, pieceMaterial(p.mat));
  const materials = [pieceMaterial(p.mat), pieceMaterial("fr4_edge")];
  const face = {};
  for (const texture of textures) {
    face[texture.face] = {texture, index:materials.length};
    materials.push(faceMaterial(texture, p.mat));
  }
  // PCB extrusions point toward -Y, so their local start cap is the component face.
  const reversed = new THREE.Vector3(0,0,1).applyEuler(new THREE.Euler(...p.rot.map(a => a * D2R))).y < -.5;
  const {position, uv, normal} = geo.attributes;
  const [caps, rim] = geo.groups;
  geo.clearGroups();
  let start = caps.start, previous;
  for (let i = caps.start; i < caps.start + caps.count; i += 3) {
    const cap = ((normal.getZ(i) > 0) !== reversed) ? face.top : face.bottom;
    const index = cap?.index ?? 0;
    if (i > caps.start && previous !== index) {
      geo.addGroup(start, i - start, previous);
      start = i;
    }
    previous = index;
    if (cap) {
      const {origin_mm:[u, v], size_mm:[w, h]} = cap.texture;
      for (let j = i; j < i + 3; j++) uv.setXY(j, (position.getX(j) - u) / w, (position.getY(j) - v) / h);
    }
  }
  geo.addGroup(start, caps.start + caps.count - start, previous);
  if (p.plated?.length) {
    const plateIndex = materials.push(pieceMaterial({color:"#b58b4a", metal:.72, rough:.42})) - 1;
    start = rim.start;
    previous = undefined;
    for (let i = start; i < rim.start + rim.count; i += 3) {
      const isPlate = p.plated.some(([x, y, r]) => [i, i + 1, i + 2].every(j =>
        Math.abs(Math.hypot(position.getX(j) - x, position.getY(j) - y) - r) < .004));
      const index = isPlate ? plateIndex : 1;
      if (i > rim.start && previous !== index) {
        geo.addGroup(start, i - start, previous);
        start = i;
      }
      previous = index;
    }
    geo.addGroup(start, rim.start + rim.count - start, previous);
  } else {
    geo.addGroup(rim.start, rim.count, 1);
  }
  return new THREE.Mesh(geo, materials);
}
function threadGeometry({d, pitch, length}) {
  // 60° flanks, P/8 crest and P/4 root. The radius follows a right-hand helix.
  const slices = 48, rings = Math.ceil(length / pitch * 22);
  const major = d / 2, minor = Math.max(major * .44, major - pitch * .5413);
  const vertices = [], triangles = [];
  for (let j = 0; j <= rings; j++) {
    const y = length * j / rings;
    for (let i = 0; i < slices; i++) {
      const angle = 2 * Math.PI * i / slices;
      const phase = Math.abs(THREE.MathUtils.euclideanModulo(y / pitch - i / slices + .5, 1) - .5);
      const profile = 1 - THREE.MathUtils.clamp((phase - .0625) / .3125, 0, 1);
      const r = Math.min(major - Math.max(0, pitch * .32 - Math.min(y, length - y)), minor + (major - minor) * profile);
      vertices.push(r * Math.cos(angle), y - length / 2, r * Math.sin(angle));
      if (j === rings) continue;
      const a = j * slices + i, b = j * slices + (i + 1) % slices;
      triangles.push(a, a + slices, b, b, a + slices, b + slices);
    }
  }
  const first = vertices.length / 3;
  vertices.push(0, -length / 2, 0, 0, length / 2, 0);
  for (let i = 0; i < slices; i++) {
    const j = (i + 1) % slices;
    triangles.push(first, i, j, first + 1, rings * slices + j, rings * slices + i);
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.Float32BufferAttribute(vertices, 3));
  geo.setIndex(triangles);
  geo.computeVertexNormals();
  return geo;
}
function solidFaceTriangles(face, points, u, v, area) {
  const key = (a, b) => a < b ? a + ":" + b : b + ":" + a;
  const boundary = new Set();
  let start = 0;
  for (const loop of face) {
    loop.forEach((_, i) => boundary.add(key(start + i, start + (i + 1) % loop.length)));
    start += loop.length;
  }
  // Earcut can skip boundary vertices when its horizontal hole bridge follows an edge.
  for (const tilt of [0, .371, -.371, .127, -.681, 1.07]) {
    const loops = face.map(loop => loop.map(p => new THREE.Vector2(p[u] + tilt * p[v], p[v] - tilt * p[u])));
    const triangles = THREE.ShapeUtils.triangulateShape(loops[0], loops.slice(1));
    if (triangles.some(triangle => Math.abs(area(...triangle.map(i => points[i]))) < 1e-8)) continue;
    const uses = new Map();
    for (const [a, b, c] of triangles) {
      for (const edge of [key(a, b), key(b, c), key(c, a)]) uses.set(edge, (uses.get(edge) ?? 0) + 1);
    }
    if ([...boundary].every(edge => uses.get(edge) === 1) &&
        [...uses].every(([edge, count]) => count === (boundary.has(edge) ? 1 : 2))) return triangles;
  }
  throw new Error("A printed face could not be triangulated with its shared boundaries.");
}
function solidGeometry(faces) {
  const vertices = [];
  for (const face of faces) {
    const outer = face[0];
    const normal = new THREE.Vector3();
    const origin = new THREE.Vector3(...outer[0]);
    for (let i = 1; i + 1 < outer.length; i++) {
      const a = new THREE.Vector3(...outer[i]).sub(origin);
      const b = new THREE.Vector3(...outer[i + 1]).sub(origin);
      normal.add(a.cross(b));
    }
    const components = normal.toArray();
    const axis = components.reduce((max, v, i) => Math.abs(v) > Math.abs(components[max]) ? i : max, 0);
    const u = (axis + 1) % 3, v = (axis + 2) % 3;
    const points = face.flat();
    const area = (p, q, r) => (q[u] - p[u]) * (r[v] - p[v]) - (q[v] - p[v]) * (r[u] - p[u]);
    for (const [a, b, c] of solidFaceTriangles(face, points, u, v, area)) {
      const p = points[a], q = points[b], r = points[c];
      if (area(p, q, r) * components[axis] > 0) vertices.push(...p, ...q, ...r);
      else vertices.push(...p, ...r, ...q);
    }
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.Float32BufferAttribute(vertices, 3));
  geometry.computeVertexNormals();
  return geometry;
}
function pieceMesh(p, textures) {
  if (p.t === "extrude") return extruded(p, textures);
  if (p.t === "label") {
    const c = document.createElement("canvas"), ctx = c.getContext("2d");
    c.width = 640;
    c.height = Math.min(1024, Math.ceil(640 * p.size[1] / p.size[0]));
    const lines = p.text.split("\n"), row = c.height / (lines.length + .3);
    ctx.font = `bold ${Math.floor(row * .70)}px "Segoe UI",sans-serif`;
    ctx.fillStyle = p.mat.color || "#e1dfd6";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    lines.forEach((line, i) => ctx.fillText(line, c.width / 2, (i + .65) * row, c.width * .98));
    const label = new THREE.Mesh(new THREE.PlaneGeometry(...p.size), new THREE.MeshBasicMaterial({
      map:canvasTexture(c), transparent:true, depthWrite:false, polygonOffset:true, polygonOffsetFactor:-2}));
    label.userData.decal = true;
    return label;
  }
  let geo;
  switch (p.t) {
    case "solid": geo = solidGeometry(p.faces); break;
    case "box": geo = p.radius ? new RoundedBoxGeometry(...p.size, 2, p.radius) : new THREE.BoxGeometry(...p.size); break;
    case "cyl": geo = new THREE.CylinderGeometry(p.r2 ?? p.r, p.r, p.h, p.seg || 48); break;
    case "cone": geo = new THREE.ConeGeometry(p.r, p.h, p.seg || 32); break;
    case "sphere": geo = new THREE.SphereGeometry(p.r, p.seg || 32, 18); break;
    case "torus": geo = new THREE.TorusGeometry(p.r, p.tube, 12, 56); geo.rotateX(Math.PI / 2); break;
    case "lathe": geo = new THREE.LatheGeometry(p.profile.map(q => new THREE.Vector2(...q)), 72); break;
    case "tube": {
      const points = p.path.map(q => new THREE.Vector3(...q));
      const path = new THREE.CurvePath();
      for (let i = 1; i < points.length; i++) path.add(new THREE.LineCurve3(points[i - 1], points[i]));
      geo = new THREE.TubeGeometry(path, Math.max(12, (points.length - 1) * 3), p.r, 10);
      break;
    }
    case "prism": geo = new THREE.CylinderGeometry(p.r, p.r, p.h, p.n); geo.rotateY(Math.PI / 2); break;
    case "thread": geo = threadGeometry(p); break;
    default: throw new Error("Unknown recipe piece " + p.t);
  }
  return new THREE.Mesh(geo, pieceMaterial(p.mat));
}
const recipeMeshes = new Map();
function recipeMesh(recipe, sharedMaterials=false) {
  let root = recipeMeshes.get(recipe);
  if (!root) {
    root = new THREE.Group();
    const textures = Object.values(recipe.textures || {});
    for (const p of recipe.pieces) {
      const mesh = pieceMesh(p, textures.filter(t => t.piece === p.name && p.name));
      mesh.name = p.name || p.t;
      mesh.position.set(...p.at);
      mesh.rotation.set(...p.rot.map(a => a * D2R));
      mesh.castShadow = !mesh.userData.decal && eachMaterial(mesh).every(m => m.opacity > .75);
      mesh.receiveShadow = !mesh.userData.decal;
      const repeat = p.repeat || {}, axis = repeat.axis || "y";
      const count = repeat.linear ?? repeat.polar ?? 1;
      for (let i = 0; i < count; i++) {
        const copy = i ? mesh.clone() : mesh;
        if (repeat.linear) copy.position.addScaledVector(new THREE.Vector3(...repeat.step), i);
        if (repeat.polar) {
          const pivot = new THREE.Group();
          pivot.rotation[axis] = i * Math.PI * 2 / count;
          pivot.add(copy);
          root.add(pivot);
        } else root.add(copy);
      }
    }
    recipeMeshes.set(recipe, root);
  }
  const group = root.clone();
  if (!sharedMaterials) {
    const materials = new Map();
    group.traverse(o => {
      if (!o.material) return;
      const copies = eachMaterial(o).map(m => {
        if (!materials.has(m)) materials.set(m, m.clone());
        return materials.get(m);
      });
      o.material = Array.isArray(o.material) ? copies : copies[0];
    });
  }
  return group;
}
function eachMaterial(obj) {
  return Array.isArray(obj.material) ? obj.material : obj.material ? [obj.material] : [];
}
const modelFor = p => (SPEC.models || {})[p.model || p.id];

function build(p) {
  const g = new THREE.Group(), s = p.size || [10,10,10], col = p.color;
  switch (p.shape) {
    case "box": g.add(boxm(s, col)); break;
    case "cylinder": g.add(cyl(s[0], s[1], col)); break;
    case "disc": g.add(cyl(s[0], s[1]||1, col)); break;
    case "sphere": g.add(new THREE.Mesh(new THREE.SphereGeometry(s[0], 24, 16), mat(col))); break;
    case "screw": { const sh = cyl(s[0]*.45, s[1], "#9aa0a6", 12); sh.position.y = -s[1]/2; const hd = cyl(s[0], 1.2, "#5f6368", 16); g.add(sh, hd); break; }
    case "motor": { const r = s[0], h = s[1]; const base = cyl(r*.95, h*.3, "#3d4148"); base.position.y = h*.15;
      const bell = cyl(r, h*.6, col||"#c7ccd1"); bell.position.y = h*.6; const cap = cyl(r*.6, h*.08, "#222"); cap.position.y = h*.94;
      const shaft = cyl(r*.11, h*.45, "#ddd", 12); shaft.position.y = h*1.15; g.add(base, bell, cap, shaft); break; }
    case "prop": { const d = s[0], w = s[1]||7; const hub = cyl(w*.45, 4, col||"#333"); g.add(hub);
      for (const a of [0, 180]) { const b = boxm([d/2-3, 1.2, w], col||"#333"); b.position.x = (d/4+1.5)*Math.cos(a*D2R); b.rotation.y = -a*D2R; b.rotation.x = .25; g.add(b); } break; }
    case "board": { const b = boxm([s[0], s[1]||1.6, s[2]], col||"#1d4e2b"); g.add(b);
      for (const pad of p.pads||[]) { const pm = boxm([pad.size?.[0]||3, .4, pad.size?.[1]||2], "#d4a72c"); pm.position.set(pad.at[0], (s[1]||1.6)/2+.2, pad.at[1]); g.add(pm);
        const t = textSprite(pad.name, "#ffffff", 40); t.scale.multiplyScalar(.45); t.position.set(pad.at[0], (s[1]||1.6)/2+2.2, pad.at[1]); g.add(t); }
      if (p.arrow) { const ar = new THREE.Mesh(new THREE.ConeGeometry(2.5, 6, 3), mat("#ffffff")); ar.rotation.x = -Math.PI/2; ar.position.set(0,(s[1]||1.6)/2+.5,-s[2]*.3); g.add(ar); }
      break; }
    case "camera": { const body = boxm(s, col||"#2b2b2b"); const lens = cyl(s[0]*.32, s[2]*.5, "#111"); lens.rotation.x = Math.PI/2; lens.position.z = -s[2]*.7;
      const glass = cyl(s[0]*.22, .5, "#3b82f6"); glass.rotation.x = Math.PI/2; glass.position.z = -s[2]*.96; g.add(body, lens, glass); break; }
    case "battery": { g.add(boxm(s, col||"#3b4a6b")); const t = textSprite(p.text||"", "#ffffff", 40); t.position.y = s[1]/2+.5; t.scale.multiplyScalar(.6); g.add(t); break; }
    case "phone": { g.add(boxm(s, "#1f2328")); const scr = boxm([s[0]*.9, .3, s[2]*.92], "#0b3d91"); scr.position.y = s[1]/2+.2; g.add(scr); break; }
    case "model": {
      const recipe = modelFor(p);
      if (recipe?.pieces?.length) g.add(recipeMesh(recipe));
      else g.add(boxm(s, p.color || "#8791a2"));
      break;
    }
  }
  if (p.text && p.shape !== "battery") { const t = textSprite(p.text); t.position.y = (p.size?.[1]||8)/2 + 6; g.add(t); }
  g.userData.bounds = new THREE.Box3().setFromObject(g);
  g.position.set(...(p.position||[0,0,0])); g.rotation.set(...(p.rotation||[0,0,0]).map(v=>v*D2R));
  if (p.shape !== "model") g.traverse(o => { if (o.isMesh) { o.castShadow = true; o.receiveShadow = true; } });
  g.userData.home = g.position.clone();
  g.userData.homeQ = g.quaternion.clone();
  g.visible = false; scene.add(g); return g;
}
function portInfo(part, name) {
  const model = modelFor(part.spec);
  const key = model?.aliases?.[name] || name;
  return model?.ports?.[key] || part.spec.ports?.[key];
}
function anchorWorld(ref, legacy=false) {
  const [pid, name] = String(ref).split(":"), part = parts[pid];
  if (!part) return new THREE.Vector3();
  const model = modelFor(part.spec);
  const point = (legacy && model?.anchors?.[name]) || portInfo(part, name)?.at || part.spec.anchors?.[name] || [0,0,0];
  return part.obj.localToWorld(new THREE.Vector3(...point));
}
function portDirection(ref) {
  const [id, name] = ref.split(":"), part = parts[id];
  const dir = new THREE.Vector3(...(part && portInfo(part, name)?.dir || [0, 1, 0]));
  if (!part) return dir;
  return dir.transformDirection(part.obj.matrixWorld);
}
const resolvePt = p => typeof p === "string" ? anchorWorld(p, true).toArray() : p;
const parts = Object.create(null), groups = Object.create(null);
for (const p of SPEC.parts) { parts[p.id] = {spec:p, obj:build(p)}; if (p.group) (groups[p.group] ||= []).push(p.id); }
const expand = refs => (refs||[]).flatMap(r => groups[r] || [r]);
const faded = opacity => Math.max(theme.fade, opacity);
function setOpacity(obj, opacity) {
  obj.traverse(o => {
    for (const m of eachMaterial(o)) {
      m.userData.baseOpacity ??= m.opacity;
      m.userData.baseTransparent ??= m.transparent;
      m.userData.baseDepthWrite ??= m.depthWrite;
      m.opacity = m.userData.baseOpacity * opacity;
      const transparent = m.userData.baseTransparent || opacity < .999;
      if (transparent !== m.transparent) { m.transparent = transparent; m.needsUpdate = true; }
      m.depthWrite = m.userData.baseDepthWrite && opacity >= .75;
    }
    if (o.isMesh) {
      o.userData.baseShadow ??= o.castShadow;
      o.castShadow = o.userData.baseShadow && opacity > .75;
    }
  });
}
function setGlow(obj, on) {
  obj.traverse(o => {
    for (const material of eachMaterial(o)) material.emissive?.set(on ? 0x11080b : 0x000000);
  });
}
const escape = s => String(s ?? "").replace(/[&<>"']/g, ch =>
  ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[ch]);
const safeColor = color => /^#[0-9a-f]{3,8}$/i.test(color) ? color : "#8c959f";
let extras = [], movingExtras = [];
function clearExtras() {
  for (const obj of extras) {
    scene.remove(obj);
    obj.traverse(o => {
      // Ghosts share the original model's geometry and non-mesh materials.
      if (!obj.userData.ghost) o.geometry?.dispose();
      if (!obj.userData.ghost || o.isMesh) for (const m of eachMaterial(o)) m.dispose();
    });
  }
  extras = [];
  movingExtras = [];
}
function addExtra(obj) { scene.add(obj); extras.push(obj); return obj; }
function wireCurve(w) {
  if (w.points) return new THREE.CatmullRomCurve3(w.points.map(p => new THREE.Vector3(...resolvePt(p))));
  const a = anchorWorld(w.from), b = anchorWorld(w.to);
  const reach = THREE.MathUtils.clamp(a.distanceTo(b) * .43, 2, 25);
  return new THREE.CubicBezierCurve3(a, a.clone().addScaledVector(portDirection(w.from), reach),
    b.clone().addScaledVector(portDirection(w.to), reach), b);
}
function addWire(w) {
  const radius = w.radius ?? (w.points ? .7 : .48);
  const mesh = addExtra(new THREE.Mesh(new THREE.BufferGeometry(), mat(w.color || "#d1242f", {roughness:.61})));
  const label = w.label ? {at:[0,0,0], text:w.label} : null;
  const update = () => {
    const curve = wireCurve(w);
    mesh.geometry.dispose();
    mesh.geometry = new THREE.TubeGeometry(curve, 48, radius, 9);
    mesh.userData.wirePoints = curve.getSpacedPoints(16);
    if (label) label.at = curve.getPoint(.5).toArray();
  };
  update();
  if (!w.points || w.points.some(p => typeof p === "string")) movingExtras.push(update);
  return label;
}
const ARROW_HEAD_RATIO = .25;
const DEFAULT_ARROW_LENGTH = 18;
const forceLength = f => Math.min(70, Math.max(14, f.newtons * (SPEC.forceScale || 10)));
function directionArrow(dir, length, color) {
  const headLength = Math.min(9, length * ARROW_HEAD_RATIO);
  const shaftLength = length - headLength, headRadius = headLength * .36;
  const material = new THREE.MeshBasicMaterial({color, transparent:true, depthTest:false, depthWrite:false, toneMapped:false});
  const shaft = new THREE.Mesh(new THREE.CylinderGeometry(headRadius * .41, headRadius * .41, shaftLength, 10), material);
  const head = new THREE.Mesh(new THREE.ConeGeometry(headRadius, headLength, 16), material);
  shaft.position.y = shaftLength / 2;
  head.position.y = length - headLength / 2;
  shaft.renderOrder = head.renderOrder = 10;
  const arrow = new THREE.Group();
  arrow.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir);
  arrow.add(shaft, head);
  return arrow;
}
function spinArrow(at, dir) {
  // Arc lies flat; increasing angle is counter-clockwise seen from above. Mirror x for clockwise.
  const outer = new THREE.Group(), arc = new THREE.Group(), col = dir === "cw" ? "#1f6feb" : "#db2777", R = 14, A = Math.PI*1.4;
  arc.add(new THREE.Mesh(new THREE.TorusGeometry(R, .9, 8, 48, A), mat(col)));
  const tip = new THREE.Mesh(new THREE.ConeGeometry(2.4, 5, 16), mat(col)); tip.position.set(R*Math.cos(A), R*Math.sin(A), 0); tip.rotation.z = A; arc.add(tip);
  arc.rotation.x = -Math.PI/2; if (dir === "cw") arc.scale.x = -1; outer.add(arc);
  const t = textSprite(dir === "cw" ? "CW" : "CCW", col, 40); t.position.y = 7; t.scale.multiplyScalar(.6); outer.add(t);
  outer.position.set(...at); outer.userData.spin = dir === "cw" ? -1 : 1; scene.add(outer); return outer;
}
const ICONS = {
  calc:'<rect x="5" y="2" width="14" height="20" rx="2"/><path d="M8 6h8M8 11h2M14 11h2M8 15h2M14 15h2M8 19h8"/>',
  multimeter:'<rect x="5" y="2" width="14" height="20" rx="2"/><rect x="8" y="5" width="8" height="5"/><circle cx="12" cy="16" r="3"/>',
  smoke:'<path d="M6 18c-2 0-3-2-2-3 1-2 3-1 4-3 1-3 5-3 6 0 2-1 5 1 4 3s-2 3-4 3z"/>',
  eye:'<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  "props-off":'<circle cx="12" cy="12" r="2"/><path d="M12 10V3M12 14v7M3 3l18 18"/>',
  usb:'<path d="M12 2v16M8 6l4-4 4 4M7 12h10M12 18a2 2 0 1 0 0 4 2 2 0 0 0 0-4"/>',
  plug:'<path d="M8 2v5M16 2v5M6 7h12v4a6 6 0 0 1-12 0zM12 17v5"/>',
  phone:'<rect x="6" y="2" width="12" height="20" rx="2"/><path d="M11 18h2"/>',
  hover:'<path d="M4 9h6M14 9h6M7 9v3h10V9M12 12v4M8 20h8"/>',
  battery:'<rect x="2" y="7" width="18" height="10" rx="2"/><path d="M22 10v4M6 10v4M10 10v4"/>',
  fire:'<path d="M12 2c1 4 6 6 6 12a6 6 0 0 1-12 0c0-3 2-5 3-7 1 2 2 3 3 3-1-3 0-6 0-8z"/>',
  temp:'<path d="M14 14.8V4a2 2 0 0 0-4 0v10.8a4 4 0 1 0 4 0z"/>',
  radio:'<rect x="3" y="8" width="18" height="13" rx="2"/><path d="M7 8 17 3M8 15h.01M16 15h.01"/>'
};
const icon = n => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${ICONS[n]||""}</svg>`;

let step = 0, anim = [];
const nav = document.getElementById("nav"), dots = document.getElementById("dots");
const counter = document.getElementById("stepcounter"), kitOffset = Number(!!SPEC.steps[0].kit);
SPEC.steps.forEach((st, i) => {
  const dot = document.createElement("button");
  dot.className = "dot";
  dot.setAttribute("aria-label", st.kit ? "What you need" : `Step ${i + 1 - kitOffset}: ${st.title || ""}`);
  dot.onclick = () => go(i);
  dots.append(dot);
});
function fitNavigation() {
  dots.hidden = false;
  counter.hidden = true;
  const useCounter = nav.scrollWidth > nav.clientWidth;
  dots.hidden = useCounter;
  counter.hidden = !useCounter;
}
function updateNavigation() {
  [...dots.children].forEach((dot, i) => {
    dot.classList.toggle("on", i === step);
    dot.classList.toggle("done", i < step);
    if (i === step) dot.setAttribute("aria-current", "step");
    else dot.removeAttribute("aria-current");
  });
  const stepCount = SPEC.steps.length - kitOffset;
  counter.textContent = SPEC.steps[step].kit ? "Parts" : `${step + 1 - kitOffset} / ${stepCount}`;
  document.getElementById("prev").disabled = step === 0;
  document.getElementById("next").disabled = step === SPEC.steps.length - 1;
  fitNavigation();
}
function stepState(i) {
  const shown = new Set();
  for (let k = 0; k <= i; k++) { for (const id of expand(SPEC.steps[k].add)) shown.add(id); for (const id of expand(SPEC.steps[k].remove)) shown.delete(id); }
  return shown;
}
// Kit coordinates are screen pixels, with a dedicated row under each mesh for its caption.
let kit;
function kitOrientation(spec, size) {
  const recipe = modelFor(spec);
  if (recipe?.kit_view?.rot) {
    return new THREE.Quaternion().setFromEuler(new THREE.Euler(...recipe.kit_view.rot.map(angle => angle * D2R)));
  }
  const axes = ["x", "y", "z"].sort((a, b) => size[a] - size[b]);
  const board = ["dev_board", "oled_panel"].includes(recipe?.family) || ["board", "phone"].includes(spec.shape);
  const front = ["glasses"].includes(recipe?.family) || spec.shape === "camera";
  const normal = new THREE.Vector3();
  normal[board ? "y" : front ? "z" : axes[0]] = front ? -1 : 1;
  const facing = new THREE.Quaternion().setFromUnitVectors(normal, new THREE.Vector3(0, 0, 1));
  const length = new THREE.Vector3();
  length[axes[2]] = 1;
  length.applyQuaternion(facing);
  if (!front && size[axes[2]] > size[axes[1]] * 1.45 && Math.abs(length.y) > .5) {
    facing.premultiply(new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 0, 1), -Math.PI / 2));
  }
  const tilt = new THREE.Euler(board ? -.37 : .23, board ? -.30 : -.20, 0);
  return facing.premultiply(new THREE.Quaternion().setFromEuler(tilt));
}
function buildKit() {
  const byLabel = new Map();
  for (const part of Object.values(parts)) {
    const key = part.spec.label || modelFor(part.spec)?.label || part.spec.id;
    if (!byLabel.has(key)) byLabel.set(key, []);
    byLabel.get(key).push(part);
  }
  const entries = [];
  for (const [label, items] of byLabel) {
    const qty = items.reduce((n, {spec}) => n + (spec.qty ?? 1), 0);
    if (qty <= 0) continue;
    const first = items[0].spec;
    const same = items.every(({spec}) => spec.shape === first.shape &&
      JSON.stringify(spec.size) === JSON.stringify(first.size) &&
      JSON.stringify(spec.params) === JSON.stringify(first.params) &&
      (spec.family ? spec.family === first.family : modelFor(spec)?.id === modelFor(first)?.id));
    const show = same ? [items[0]] : items, homeBox = new THREE.Box3();
    const useHome = show.length > 1;
    for (const {obj} of show) {
      obj.position.copy(useHome ? obj.userData.home : new THREE.Vector3());
      obj.quaternion.copy(useHome ? obj.userData.homeQ : new THREE.Quaternion());
      obj.scale.setScalar(1);
      obj.updateMatrixWorld(true);
      homeBox.expandByObject(obj);
    }
    const orientation = kitOrientation(first, homeBox.getSize(new THREE.Vector3())), box = new THREE.Box3();
    const poses = show.map(({obj}) => {
      obj.position.applyQuaternion(orientation);
      obj.quaternion.premultiply(orientation);
      obj.updateMatrixWorld(true);
      box.expandByObject(obj);
      return {obj, position:obj.position.clone(), quaternion:obj.quaternion.clone()};
    });
    const approximate = items.some(({spec}) =>
      (modelFor(spec)?.lod ?? (!["box", "model"].includes(spec.shape) && spec.size ? 1 : 0)) === 0);
    const fits = [...new Set(items.map(({spec}) => modelFor(spec)))].filter(recipe => recipe?.printable && recipe.fits?.length);
    entries.push({label, qty, poses, box, approximate, fits});
  }
  return entries;
}
function layoutKit(w, h) {
  const left = 15, right = w - left, head = document.getElementById("head");
  const kitTools = document.getElementById("kittools");
  const closedTools = [...kitTools.querySelectorAll(":scope > details:not([hidden]) > summary")]
    .reduce((height, summary) => height + summary.offsetHeight + 14, 0);
  const top = Math.max(sidebar.offsetTop + head.offsetHeight, kitTools.offsetTop + closedTools) + 5;
  const bottom = nav.offsetTop - 8;
  const width = right - left, height = Math.max(1, bottom - top);
  const quiet = document.body.classList.contains("quiet"), caption = quiet ? 15 : 29;
  const count = kit.length;
  let columns = 1, score = -Infinity;
  for (let cols = 1; cols <= count; cols++) {
    const cellW = width / cols, cellH = height / Math.ceil(count / cols);
    if (cols > 1 && cellW < 70) break;
    const fit = Math.min(cellW * .83, cellH - caption - 5);
    if (fit > score) { score = fit; columns = cols; }
  }
  const cw = width / columns, ch = height / Math.max(1, Math.ceil(count / columns));
  labels.innerHTML = kit.map(({label, qty, poses, box}, i) => {
    const size = box.getSize(new THREE.Vector3()), center = box.getCenter(new THREE.Vector3());
    const col = i % columns, row = Math.floor(i / columns), inRow = Math.min(columns, count - row * columns);
    const x = left + (col + .5 + (columns - inRow) / 2) * cw, y = top + row * ch;
    const heroH = Math.max(1, ch - caption - 7);
    const scale = Math.min(cw * .84 / Math.max(size.x, 1), heroH * .96 / Math.max(size.y, 1));
    for (const {obj, position, quaternion} of poses) {
      obj.visible = true;
      obj.quaternion.copy(quaternion);
      obj.scale.setScalar(scale);
      obj.position.copy(position).sub(center).multiplyScalar(scale);
      obj.position.x += x;
      obj.position.y -= y + heroH / 2;
    }
    const short = label.split(/[(,]/)[0].trim() || label;
    return `<div class="kit-label" title="${escape(label)}" style="left:${x - cw / 2 + 2}px;top:${y + heroH + 3}px;width:${cw - 4}px"><b>${qty}×</b>${quiet ? "" : " " + escape(short)}</div>`;
  }).join("");
  Object.assign(kitCamera, {right:w, bottom:-h});
  kitCamera.updateProjectionMatrix();
  labelsDirty = true;
}

// ---- voice: read each step aloud; listen for "next", "back", "repeat", "show text"
let voiceOn = false;
function spoken(st) {
  if (st.say) return st.say;
  const lines = (st.do || []).map(d => (typeof d === "string" ? d : d.text).replace(/\*\*/g, "").replace(/→/g, " to "));
  const warn = (SPEC.draft ? [] : st.checks || []).filter(c => c.bad).map(c => "Careful: " + c.expect);
  return [`Step ${step + 1 - (SPEC.steps[0].kit ? 1 : 0)}. ${st.title || ""}.`, ...lines, ...warn].join(" ");
}
function speak() {
  if (!voiceOn || !("speechSynthesis" in window)) return;
  speechSynthesis.cancel(); const u = new SpeechSynthesisUtterance(spoken(SPEC.steps[step])); u.rate = 0.95; speechSynthesis.speak(u);
}

function go(i) {
  const fromKit = SPEC.steps[step]?.kit;
  step = Math.max(0, Math.min(SPEC.steps.length - 1, i));
  const st = SPEC.steps[step];
  app.classList.toggle("kit", !!st.kit);
  grid.visible = floor.visible = bench.visible = contacts.visible = !st.kit;
  gizmo.hidden = !!st.kit;
  controls.enabled = !st.kit;
  selectedPort = null; pinnedPort = false;
  const printOnly = !SPEC.steps.some(s => s.kit) && printable.size > 0;
  const kitTools = document.getElementById("kittools");
  kitTools.hidden = !st.kit && !printOnly;
  kitTools.classList.toggle("print-only", printOnly);
  document.getElementById("kitparts").hidden = !st.kit;
  if (st.kit) { goKit(st); return; }
  const shown = stepState(step), fresh = new Set(expand(st.add)), hi = new Set([...fresh, ...expand(st.highlight)]);
  const poses = Object.assign(Object.create(null), ...SPEC.steps.slice(0, step + 1).map(s => s.poses || {}));
  const now = performance.now();
  anim = [];
  for (const [id, part] of Object.entries(parts)) {
    const {obj} = part;
    const wasVisible = obj.visible && !fromKit;
    const to = poses[id]?.position ? new THREE.Vector3(...poses[id].position) : obj.userData.home;
    const qTo = poses[id]?.quaternion ? new THREE.Quaternion(...poses[id].quaternion).normalize() : obj.userData.homeQ;
    const from = wasVisible ? obj.position.clone() : to.clone();
    const qFrom = wasVisible ? obj.quaternion.clone() : qTo.clone();
    const opacity = part.opacity = hi.size && !hi.has(id) ? (st.fade ?? .35) : 1;
    const reveal = fresh.has(id) && !wasVisible;
    obj.visible = shown.has(id);
    obj.scale.setScalar(1);
    setGlow(obj, hi.has(id));
    if (reveal && go.started) from.add(new THREE.Vector3(...(st.explode || [0, 40, 0])));
    const flip = (st.flip || []).find(f => f.part === id);
    if (flip) qFrom.setFromEuler(new THREE.Euler(...flip.from.map(v => v * D2R)));
    const move = obj.visible && (reveal || flip || from.distanceToSquared(to) > 1e-10 || qFrom.angleTo(qTo) > 1e-6);
    obj.position.copy(move ? from : to);
    obj.quaternion.copy(move ? qFrom : qTo);
    setOpacity(obj, reveal && go.started ? 0 : faded(opacity));
    if (move) anim.push({obj, from, to, qFrom, qTo, opacity, reveal:reveal && go.started, t0:now, dur:flip ? 1400 : 850});
  }
  clearExtras();
  st._forceLabels = [];
  for (const {obj} of Object.values(parts)) obj.updateMatrixWorld(true);
  for (const w of [...(st.wires || []), ...(st.connect || [])]) {
    const label = addWire(w);
    if (label) st._forceLabels.push(label);
  }
  for (const a of st.arrows || []) {
    const dir = new THREE.Vector3(...(a.dir || [0, 1, 0])).normalize(), len = a.len || DEFAULT_ARROW_LENGTH;
    const ah = addExtra(directionArrow(dir, len, a.color || "#4795ff"));
    const label = {at:[0,0,0], text:a.text, color:"blue"};
    const update = () => {
      ah.position.set(...resolvePt(a.at));
      const tip = ah.position.clone().addScaledVector(dir, len);
      ah.userData.wirePoints = [ah.position, ah.position.clone().lerp(tip, .5), tip];
      label.at = tip.toArray();
    };
    if (a.text) st._forceLabels.push(label);
    update();
    if (typeof a.at === "string") movingExtras.push(update);
  }
  for (const wgo of st.wrong||[]) {
    const src = parts[wgo.part]?.obj; if (!src) continue;
    const ghost = src.clone(true); ghost.visible = true;
    ghost.userData.ghost = true;
    ghost.traverse(o => {
      if (!o.isMesh) return;
      o.castShadow = false;
      o.material = mat("#cf222e", {opacity:.53, transparent:true, depthWrite:false});
      if (o.userData.decal) o.visible = false;
    });
    ghost.position.copy(anim.find(a => a.obj === src)?.to || src.position).add(new THREE.Vector3(...(wgo.offset || [0, 0, 40])));
    ghost.rotation.set(...wgo.rotation.map(v => v*D2R));
    addExtra(ghost);
    (st._forceLabels ||= []).push({at: ghost.position.clone().add(new THREE.Vector3(0, 12, 0)).toArray(), text: "✗ " + (wgo.text || "not this way"), color: "red"});
    (st._forceLabels ||= []).push({at: (anim.find(a => a.obj === src)?.to || src.position).clone().add(new THREE.Vector3(0, 12, 0)).toArray(), text: "✓ " + (wgo.right || "this way"), color: "green"});
  }
  for (const a of st.spins||[]) extras.push(spinArrow(a.at, a.dir));
  for (const f of st.forces||[]) {
    const dir = new THREE.Vector3(...f.dir).normalize(), len = forceLength(f);
    const ah = addExtra(directionArrow(dir, len, f.color || "#f59e0b"));
    ah.position.set(...f.at);
    const tip = ah.position.clone().addScaledVector(dir, len);
    ah.userData.wirePoints = [ah.position, ah.position.clone().lerp(tip, .5), tip];
    if (f.label) st._forceLabels.push({at:tip.toArray(), text:f.label, color:f.labelColor || ""});
  }
  document.getElementById("stepno").textContent = step + 1 - kitOffset;
  document.getElementById("stepname").textContent = st.title || "";
  // "do": the numbered how-to for this step. **bold** marks pad/part names; {#color} puts a wire-colour dot.
  const dol = document.getElementById("do"); dol.innerHTML = "";
  for (const item of st.do || []) {
    const li = document.createElement("li"), text = typeof item === "string" ? item : item.text;
    if (item.color) { const w = document.createElement("span"); w.className = "wire"; w.style.background = item.color; li.appendChild(w); }
    text.split(/(\*\*[^*]+\*\*)/).forEach(part => { if (!part) return;
      const n = part.startsWith("**") ? document.createElement("b") : document.createTextNode(part.replace(/\*\*/g, ""));
      if (part.startsWith("**")) n.textContent = part.slice(2, -2); li.appendChild(n); });
    dol.appendChild(li);
  }
  const box = document.getElementById("partsbox"), counts = new Map();
  for (const id of fresh) { const p = parts[id].spec, key = p.label || p.id; const c = counts.get(key) || {n:0, p}; c.n += p.qty ?? 1; counts.set(key, c); }
  for (const b of st.bring||[]) counts.set(b.label, {n:b.qty||1, p:{color:b.color||"#8c959f", badges:b.badges}});
  for (const [k, c] of counts) if (!c.n) counts.delete(k);   // moved parts (qty 0) are not new parts to fetch
  box.innerHTML = [...counts].map(([k,{n,p}]) => `<div class="prow"><span class="sw" style="background:${safeColor(p.color)}"></span><span class="qty">${n}×</span><span>${escape(k)}</span></div>` + (p.badges?.length ? `<div class="badges">${p.badges.map(b=>`<span class="badge">${escape(b)}</span>`).join("")}</div>` : "")).join("");
  box.hidden = !!st.hideParts || !counts.size;
  document.getElementById("checks").innerHTML = (SPEC.draft ? [] : st.checks || []).map(c => `<div class="check ${c.ask ? 'ask' : c.bad ? 'warn' : ''}">${icon(c.icon)}<span>${escape(c.expect)}</span>${c.ask ? '<span style="color:var(--ask)">?</span>' : c.bad ? '<span style="color:var(--bad)">✗</span>' : '<span style="color:var(--ok)">✓</span>'}</div>`).join("");
  showMore(st);
  document.getElementById("instructions").scrollTop = 0;
  updateNavigation();
  focus = stepFocus(st, shown, hi, poses);
  prepareCallouts(st);
  resize(true, go.started);
  go.started = true;
  if (!EMBED) location.hash = "step-" + (step + 1);
  placeShadows(); speak();
}
function goKit(st) {
  anim = []; clearExtras();
  camT0 = 0;
  kit ||= buildKit();
  for (const {obj} of Object.values(parts)) { obj.visible = false; setGlow(obj, false); setOpacity(obj, 1); }
  document.getElementById("kitlist").innerHTML = kit.map(g =>
    `<div class="prow"><span class="qty">${g.qty}×</span><span>${escape(g.label)}` +
    (g.approximate ? ' <span class="badge">approximate</span>' : "") + "</span></div>" +
    g.fits.map(recipe => '<details class="kitfits"><summary>' +
      escape(g.fits.length > 1 ? recipe.label + " print clearances" : "Print clearances") +
      '</summary><ul>' + recipe.fits.map(f =>
        `<li>${escape(f.feature)} for ${escape(f.mates_with)} · ${f.nominal_mm} → ${f.drawn_mm} mm (${escape(f.fit)})</li>`
      ).join("") + "</ul></details>").join("")).join("");
  st.say ||= "Here is everything you need. " + kit.map(g => `${g.qty} ${g.label}`).join(", ") + ".";
  document.getElementById("stepno").textContent = "";
  document.getElementById("stepname").textContent = st.title || "What you need";
  document.getElementById("do").innerHTML = ""; document.getElementById("partsbox").hidden = true;
  document.getElementById("checks").innerHTML = ""; showMore(st);
  updateNavigation();
  resize(true);
  go.started = true;
  if (!EMBED) location.hash = "step-" + (step + 1);
  speak();
}
// "Why?" panel: plain reason, a metaphor with its mapping, and the detailed read-more text.
function showMore(st) {
  const more = document.getElementById("more"), tabs = document.getElementById("tabs"), body = document.getElementById("moretext");
  const w = st.why || {}, views = [];
  if (w.plain) views.push(["Why", () => {
    body.textContent = w.plain;
    for (const [cls, txt] of [["verdict-ok", w.works && "✓ " + w.works], ["verdict-bad", w.fails && "✗ " + w.fails]]) {
      if (!txt) continue; const d = document.createElement("div"); d.className = cls; d.style.marginTop = "6px"; d.textContent = txt; body.appendChild(d);
    }
  }]);
  if (w.metaphor) views.push(["Like…", () => {
    body.textContent = w.metaphor;
    if (w.mapping?.length) { const g = document.createElement("div"); g.className = "map";
      for (const [real, like] of w.mapping) for (const [tag, t] of [["b", real], ["i", "→"], ["span", like]]) { const e = document.createElement(tag); e.textContent = t; g.appendChild(e); }
      body.appendChild(g); }
  }]);
  if (st.more) views.push(["Details", () => { body.textContent = st.more; }]);
  tabs.innerHTML = "";
  views.forEach(([name, fill], k) => { const b = document.createElement("button"); b.textContent = name;
    b.onclick = e => { e.preventDefault(); [...tabs.children].forEach(x => x.classList.remove("on")); b.classList.add("on"); fill(); };
    tabs.appendChild(b); if (k === 0) { b.classList.add("on"); fill(); } });
  tabs.style.display = views.length > 1 ? "" : "none";
  document.getElementById("moresum").textContent = w.plain ? "Why?" : "Read more";
  more.style.display = views.length ? "" : "none"; more.open = false;
}
let camFrom, camTo, camT0 = 0;
document.getElementById("prev").onclick = () => go(step-1); document.getElementById("next").onclick = () => go(step+1);
const textBtn = document.getElementById("textbtn"), voiceBtn = document.getElementById("voice"), micBtn = document.getElementById("mic");
function setText(on) {
  document.body.classList.toggle("quiet", !on);
  textBtn.classList.toggle("on", on);
  if (go.started) resize(true, true);
}
setText(SPEC.text !== false);   // the step heading always shows; Aa hides the how-to lines for hands-free use
textBtn.onclick = () => setText(document.body.classList.contains("quiet"));
if (!("speechSynthesis" in window)) voiceBtn.style.display = "none";
voiceBtn.onclick = () => { voiceOn = !voiceOn; voiceBtn.classList.toggle("on", voiceOn); if (voiceOn) speak(); else speechSynthesis.cancel(); };
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
if (!SR) micBtn.style.display = "none";
let rec = null;
micBtn.onclick = () => {
  if (rec) { rec.onend = null; rec.stop(); rec = null; micBtn.classList.remove("on"); return; }
  rec = new SR(); rec.continuous = true; rec.interimResults = false; rec.lang = SPEC.lang || "en-US";
  rec.onresult = e => { const t = e.results[e.results.length - 1][0].transcript.toLowerCase();
    if (/\b(next|done|forward|okay next)\b/.test(t)) go(step + 1);
    else if (/\b(back|previous|go back)\b/.test(t)) go(step - 1);
    else if (/\b(repeat|again|what)\b/.test(t)) { voiceOn = true; voiceBtn.classList.add("on"); speak(); }
    else if (/\b(show text|text)\b/.test(t)) setText(true);
    else if (/\b(hide text)\b/.test(t)) setText(false); };
  rec.onerror = () => { micBtn.classList.remove("on"); rec = null; };
  rec.onend = () => { if (rec) rec.start(); };
  if (!voiceOn) { voiceOn = true; voiceBtn.classList.add("on"); }
  rec.start(); micBtn.classList.add("on"); speak();
};
addEventListener("keydown", e => { if (e.key === "ArrowRight") go(step+1); if (e.key === "ArrowLeft") go(step-1); });
camera.position.set(...(SPEC.camera || [150, 140, 190])); controls.target.set(...(SPEC.target || [0,0,0]));

const view = document.getElementById("view"), sidebar = document.getElementById("sidebar");
const gizmo = document.getElementById("gizmo"), compass = gizmo.getContext("2d");
const clamp = THREE.MathUtils.clamp, ease = t => 1 - Math.pow(1 - t, 3);
let frameWidth, frameHeight, area, focus, callouts = [], labelsDirty = true;
function corners({min, max}) {
  return [min.x, max.x].flatMap(x => [min.y, max.y].flatMap(y => [min.z, max.z].map(z => new THREE.Vector3(x, y, z))));
}
function partCorners(obj) {
  return obj.userData.corners ||= corners(obj.userData.bounds);
}
function stepFocus(st, shown, highlighted, poses) {
  const ids = new Set(highlighted), normals = [];
  const refPart = ref => typeof ref === "string" && ref.split(":")[0];
  for (const mate of st.mates || []) {
    ids.add(mate.part);
    if (typeof mate.to !== "string") continue;
    const [id, name] = mate.to.split(":"), part = parts[id];
    ids.add(id);
    const dir = part && portInfo(part, name)?.dir;
    if (dir) {
      const q = poses[id]?.quaternion ? new THREE.Quaternion(...poses[id].quaternion).normalize() : part.obj.userData.homeQ;
      normals.push(new THREE.Vector3(...dir).applyQuaternion(q));
    }
  }
  for (const c of [...(st.callouts || []), ...(st.arrows || [])]) if (refPart(c.at)) ids.add(refPart(c.at));
  for (const w of st.connect || []) { ids.add(refPart(w.from)); ids.add(refPart(w.to)); }
  for (const wrong of st.wrong || []) ids.add(wrong.part);
  function finalPoint(id, point) {
    const {obj} = parts[id], pose = poses[id];
    const pos = pose ? new THREE.Vector3(...pose.position) : obj.userData.home;
    const q = pose ? new THREE.Quaternion(...pose.quaternion).normalize() : obj.userData.homeQ;
    return point.clone().applyQuaternion(q).add(pos);
  }
  const primary = [...shown].filter(id => ids.has(id));
  const points = (primary.length ? primary : [...shown]).flatMap(id =>
    partCorners(parts[id].obj).map(point => finalPoint(id, point)));
  for (const arrow of [...(st.arrows || []), ...(st.forces || [])]) {
    let start;
    if (typeof arrow.at === "string") {
      const [id, name] = arrow.at.split(":"), part = parts[id];
      if (!part) continue;
      const local = modelFor(part.spec)?.anchors?.[name] || portInfo(part, name)?.at || part.spec.anchors?.[name] || [0,0,0];
      start = finalPoint(id, new THREE.Vector3(...local));
    } else start = new THREE.Vector3(...arrow.at);
    const dir = new THREE.Vector3(...(arrow.dir || [0, 1, 0])).normalize();
    const length = arrow.newtons === undefined ? arrow.len || DEFAULT_ARROW_LENGTH : forceLength(arrow);
    points.push(start, start.clone().addScaledVector(dir, length));
  }
  return {points, normals};
}
function chooseView(st) {
  const {points, normals} = focus;
  const center = new THREE.Box3().setFromPoints(points).getCenter(new THREE.Vector3());
  const target = new THREE.Vector3(...(st.target || SPEC.target || (st.camera ? [0,0,0] : center.toArray())));
  const direction = st.camera
    ? new THREE.Vector3(...st.camera).sub(target).normalize()
    : new THREE.Vector3(.72, .65, -1).normalize();
  if (!st.camera && normals.length) {
    let best = -Infinity;
    for (const x of [.72, -.72]) for (const z of [-1, 1]) {
      const option = new THREE.Vector3(x, .70, z).normalize();
      const score = normals.reduce((sum, n) => sum + option.dot(n), 0);
      if (score > best) { best = score; direction.copy(option); }
    }
  } else if (!st.camera && SPEC.camera) {
    direction.set(...SPEC.camera).sub(new THREE.Vector3(...(SPEC.target || [0,0,0]))).normalize();
  }
  const side = camera.up.clone().cross(direction).normalize();
  if (!side.lengthSq()) side.x = 1;
  const up = direction.clone().cross(side).normalize();
  const baseFocal = frameHeight / (2 * Math.tan(20 * D2R));
  const width = area.right - area.left, height = area.bottom - area.top;
  const position = st.camera ? new THREE.Vector3(...st.camera) : target.clone();
  if (!st.camera) {
    let distance = 12;
    for (const point of points) {
      const delta = point.clone().sub(target);
      const required = Math.max(Math.abs(delta.dot(side)) * baseFocal / (width * .31),
        Math.abs(delta.dot(up)) * baseFocal / (height * .31));
      distance = Math.max(distance, delta.dot(direction) + required);
    }
    position.addScaledVector(direction, points.length ? distance : 180);
  }
  const slopes = new THREE.Box2();
  for (const point of points) {
    const delta = point.clone().sub(position), depth = -delta.dot(direction);
    if (depth > camera.near) slopes.expandByPoint(new THREE.Vector2(delta.dot(side) / depth, -delta.dot(up) / depth));
  }
  const middleX = (area.left + area.right) / 2, middleY = (area.top + area.bottom) / 2;
  let focal = baseFocal, x = middleX, y = middleY;
  if (!slopes.isEmpty()) {
    if (st.camera) {
      const span = slopes.getSize(new THREE.Vector2());
      const zoomLimit = SPEC.models && Object.keys(SPEC.models).length ? 2.25 : 1.30;
      focal = Math.min(baseFocal * zoomLimit, width * .75 / Math.max(span.x, .001), height * .75 / Math.max(span.y, .001));
      // Keep the authored aim when it fits and shift the projection only enough to clear the edges.
      x = clamp(middleX, area.left + width * .10 - slopes.min.x * focal, area.right - width * .10 - slopes.max.x * focal);
      y = clamp(middleY, area.top + height * .10 - slopes.min.y * focal, area.bottom - height * .10 - slopes.max.y * focal);
    } else {
      const centerSlope = slopes.getCenter(new THREE.Vector2());
      x -= centerSlope.x * focal;
      y -= centerSlope.y * focal;
    }
  }
  return {position, target, fov:2 * Math.atan(frameHeight / (2 * focal)) / D2R, x, y};
}
function cameraPose(pose) {
  camera.position.copy(pose.position);
  controls.target.copy(pose.target);
  camera.fov = pose.fov;
  camera.setViewOffset(frameWidth, frameHeight, frameWidth / 2 - pose.x, frameHeight / 2 - pose.y, frameWidth, frameHeight);
  labelsDirty = true;
}
function resize(force=false, animate=false) {
  const w = app.clientWidth, h = app.clientHeight;
  if (!w || !h) return;
  const changed = frameWidth !== w || frameHeight !== h;
  if (changed) {
    frameWidth = w; frameHeight = h;
    renderer.setSize(w, h);
    fitNavigation();
  }
  if (SPEC.steps[step].kit) {
    if (changed || force) layoutKit(w, h);
    return;
  }
  app.style.setProperty("--view-top", `${sidebar.offsetTop + sidebar.offsetHeight + 9}px`);
  const left = view.offsetLeft, top = view.offsetTop;
  const right = left + view.clientWidth, bottom = top + view.clientHeight;
  if (!focus || right <= left || bottom <= top) return;
  if (!force && !changed && area && left === area.left && top === area.top && right === area.right && bottom === area.bottom) return;
  area = {left, top, right, bottom};
  camTo = chooseView(SPEC.steps[step]);
  if (animate) {
    camFrom = {position:camera.position.clone(), target:controls.target.clone(), fov:camera.fov,
      x:camera.view ? w / 2 - camera.view.offsetX : (left + right) / 2,
      y:camera.view ? h / 2 - camera.view.offsetY : (top + bottom) / 2};
    camT0 = performance.now();
  } else {
    camT0 = 0;
    cameraPose(camTo);
  }
}
function widgetBounds(el) {
  if (!el.offsetWidth) return null;
  return {left:el.offsetLeft, top:el.offsetTop, right:el.offsetLeft + el.offsetWidth, bottom:el.offsetTop + el.offsetHeight};
}
function prepareCallouts(st) {
  labels.replaceChildren();
  callouts = [...(st.callouts || []), ...(st._forceLabels || [])].map(c => {
    const leader = document.createElement("div"), label = document.createElement("div");
    leader.className = "leader";
    label.className = "callout " + (c.color || "");
    label.textContent = c.text;
    if (c.approximate) {
      const badge = document.createElement("span");
      badge.className = "badge";
      badge.textContent = " approximate";
      label.append(badge);
    }
    labels.append(leader, label);
    return {c, label, leader};
  });
  labelsDirty = true;
}
function screenPoint(point, activeCamera = camera) {
  const p = point.clone().project(activeCamera);
  return new THREE.Vector3((p.x + 1) * frameWidth / 2, (1 - p.y) * frameHeight / 2, p.z);
}
function screenBounds(points) {
  const projected = points.map(point => screenPoint(point)).filter(p => p.z >= -1 && p.z <= 1);
  if (!projected.length) return null;
  const box = new THREE.Box2().setFromPoints(projected);
  return {left:box.min.x, right:box.max.x, top:box.min.y, bottom:box.max.y};
}
function overlap(a, b, margin=0) {
  return Math.max(0, Math.min(a.right, b.right + margin) - Math.max(a.left, b.left - margin)) *
    Math.max(0, Math.min(a.bottom, b.bottom + margin) - Math.max(a.top, b.top - margin));
}
function calloutPoint(c) {
  if (typeof c.at !== "string") return new THREE.Vector3(...c.at);
  if (c.at.includes(":")) return anchorWorld(c.at, true).add(new THREE.Vector3(0, c.lift ?? 0, 0));
  return parts[c.at].obj.getWorldPosition(new THREE.Vector3()).add(new THREE.Vector3(0, c.lift ?? 6, 0));
}
function placeCallouts() {
  if (!callouts.length || !area) return;
  const model = screenBounds(focus.points) || area;
  const cx = (model.left + model.right) / 2, cy = (model.top + model.bottom) / 2;
  const obstacles = [widgetBounds(gizmo), widgetBounds(document.getElementById("kittools"))].filter(Boolean);
  const meshes = Object.values(parts).filter(p => p.obj.visible).map(({obj}) =>
    screenBounds(partCorners(obj).map(p => p.clone().applyMatrix4(obj.matrixWorld)))).filter(Boolean);
  const wirePoints = extras.flatMap(obj => obj.userData.wirePoints || []).map(p => screenPoint(p))
    .filter(p => p.z >= -1 && p.z <= 1);
  const placed = [];
  for (const {c, leader, label} of callouts) {
    const {x, y, z} = screenPoint(calloutPoint(c));
    const visible = z >= -1 && z <= 1 && x >= area.left && x <= area.right && y >= area.top && y <= area.bottom;
    leader.hidden = label.hidden = !visible;
    if (!visible) continue;
    label.style.width = "max-content";
    label.style.maxWidth = `${Math.min(EMBED ? 166 : 205, (area.right - area.left) * .57)}px`;
    const w = label.offsetWidth, h = label.offsetHeight;
    const angle = Math.atan2(y - cy, x - cx);
    let best, bestScore = Infinity;
    const tryPosition = (left, top, penalty) => {
      const r = {left, top, right:left + w, bottom:top + h};
      if ([...obstacles, ...placed].some(p => overlap(r, p, 5))) return;
      if (wirePoints.some(p => p.x > r.left - 2 && p.x < r.right + 2 && p.y > r.top - 2 && p.y < r.bottom + 2)) penalty += 94;
      penalty += meshes.reduce((total, b) => total + Math.min(65, overlap(r, b) / 11), 0);
      if (x >= r.left && x <= r.right && y >= r.top && y <= r.bottom) penalty += 115;
      if (penalty < bestScore) { best = r; bestScore = penalty; }
    };
    const x0 = area.left + 4, y0 = area.top + 4, x1 = area.right - w - 4, y1 = area.bottom - h - 4;
    for (const radius of [13, 25, 42, 65, 95, 135]) {
      for (const turn of [0, -.40, .40, -.82, .82, -1.35, 1.35, -2.1, 2.1, Math.PI]) {
        const dx = Math.cos(angle + turn), dy = Math.sin(angle + turn);
        const left = clamp(x + dx * (radius + w / 2) - w / 2, x0, x1);
        const top = clamp(y + dy * (radius + h / 2) - h / 2, y0, y1);
        tryPosition(left, top, Math.hypot(left + w / 2 - x, top + h / 2 - y) * .53 + Math.abs(turn) * 9);
      }
    }
    if (!best) {
      for (let top = y0; top <= y1; top += 8) for (let left = x0; left <= x1; left += 8) {
        tryPosition(left, top, Math.hypot(left + w / 2 - x, top + h / 2 - y));
      }
    }
    leader.hidden = label.hidden = !best;
    if (!best) continue;
    placed.push(best);
    label.style.left = `${best.left}px`;
    label.style.top = `${best.top}px`;
    const dx = clamp(x, best.left, best.right) - x, dy = clamp(y, best.top, best.bottom) - y;
    leader.style.cssText = `left:${x}px;top:${y}px;width:${Math.hypot(dx, dy)}px;transform:rotate(${Math.atan2(dy, dx)}rad)`;
  }
}
function drawGizmo() {
  const ctx = compass;
  ctx.setTransform(2, 0, 0, 2, 0, 0);
  ctx.clearRect(0, 0, 87, 60);
  ctx.fillStyle = getComputedStyle(app).getPropertyValue("--panel");
  ctx.beginPath();
  ctx.roundRect(.5, .5, 86, 59, 9);
  ctx.fill();
  const dark = root.dataset.guideTheme === "dark";
  for (const [dir, color, name, line] of [
    [[0,1,0], dark ? "#83e2a5" : "#17613e", "UP", 21],
    [[0,0,-1], dark ? "#ff9bc6" : "#a91453", "FRONT", 41]
  ]) {
    const d = new THREE.Vector3(...dir).transformDirection(camera.matrixWorldInverse);
    const x = 25 + d.x * 13, y = line - d.y * 12;
    const turn = Math.atan2(y - line, x - 25);
    ctx.strokeStyle = ctx.fillStyle = color;
    ctx.lineWidth = 2;
    ctx.beginPath(); ctx.moveTo(25, line); ctx.lineTo(x, y); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(x, y);
    ctx.lineTo(x - Math.cos(turn + .52) * 6, y - Math.sin(turn + .52) * 6);
    ctx.lineTo(x - Math.cos(turn - .52) * 6, y - Math.sin(turn - .52) * 6);
    ctx.fill();
    ctx.font = '750 10px "Segoe UI", sans-serif';
    ctx.textBaseline = "middle";
    ctx.fillText(name, 47, line);
  }
}
function worldBounds() {
  const box = new THREE.Box3();
  for (const {obj} of Object.values(parts)) if (obj.visible) box.expandByObject(obj);
  return box;
}
const contactPlane = new THREE.PlaneGeometry(1, 1);
function placeShadows() {
  const box = worldBounds();
  for (const mesh of [...contacts.children]) { mesh.material.dispose(); contacts.remove(mesh); }
  if (box.isEmpty()) return;
  const c = box.getCenter(new THREE.Vector3()), span = Math.max(9, box.getSize(new THREE.Vector3()).length() * .75);
  sun.position.copy(c).addScaledVector(new THREE.Vector3(.66, 1.4, .94), span);
  sun.target.position.copy(c);
  Object.assign(sun.shadow.camera, {left:-span, right:span, top:span, bottom:-span, near:.1, far:span * 5});
  sun.shadow.camera.updateProjectionMatrix();
  for (const {obj} of Object.values(parts)) {
    if (!obj.visible) continue;
    const b = new THREE.Box3().setFromObject(obj), size = b.getSize(new THREE.Vector3());
    const center = b.getCenter(new THREE.Vector3());
    const strength = 1 - Math.max(0, b.min.y - floorY) / Math.max(5, size.x, size.z);
    if (strength <= 0) continue;
    const shadow = new THREE.Mesh(contactPlane, new THREE.MeshBasicMaterial({map:contactMap, transparent:true,
      opacity:strength * .76, depthWrite:false, toneMapped:false}));
    shadow.rotation.x = -Math.PI / 2;
    shadow.position.set(center.x, floorY + .028, center.z);
    shadow.scale.set(size.x * 1.48, size.z * 1.48, 1);
    contacts.add(shadow);
  }
}
const draft = document.getElementById("draft");
if (SPEC.draft?.text) { draft.textContent = SPEC.draft.text; draft.hidden = false; }
const printMenu = document.getElementById("printmenu"), printList = document.getElementById("printlist"), printable = new Set();
for (const recipe of Object.values(SPEC.models || {})) {
  if (!recipe.printable || !recipe.pieces?.length || printable.has(recipe.id)) continue;
  printable.add(recipe.id);
  const button = document.createElement("button");
  button.textContent = recipe.label || recipe.id;
  button.onclick = () => {
    const group = recipeMesh(recipe, true), decals = [];
    group.traverse(o => { if (o.userData.decal) decals.push(o); });
    decals.forEach(o => o.removeFromParent());
    group.rotation.x = Math.PI / 2; // STL convention is Z up.
    group.position.z = -(recipe.bbox?.min[1] || 0);
    group.updateMatrixWorld(true);
    const data = new STLExporter().parse(group, {binary:true});
    const url = URL.createObjectURL(new Blob([data], {type:"model/stl"}));
    const a = document.createElement("a");
    a.download = recipe.id + ".stl"; a.href = url; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  printList.append(button);
}
printMenu.hidden = !printable.size;

const portTip = document.getElementById("porttip"), portBtn = document.getElementById("portbtn");
const portMarker = new THREE.Mesh(new THREE.TorusGeometry(1, .12, 8, 24),
  new THREE.MeshBasicMaterial({color:"#e33c82", depthTest:false, toneMapped:false}));
portMarker.renderOrder = 100;
portMarker.visible = false;
scene.add(portMarker);
let selectedPort = null, pinnedPort = false, downPoint = null, showPorts = false;
const portDots = document.getElementById("portdots");
const faceNames = new Set(["top","bottom","front","back","left","right"]);
function projectedPorts() {
  const candidates = [], position = new THREE.Vector3(), proj = new THREE.Vector3(), outward = new THREE.Vector3();
  const onKit = SPEC.steps[step].kit, activeCamera = onKit ? kitCamera : camera;
  const bounds = onKit ? {left:0, top:0, right:frameWidth, bottom:frameHeight} : area;
  for (const {obj, spec} of Object.values(parts)) {
    if (!obj.visible) continue;
    const recipe = modelFor(spec);
    for (const [key, port] of Object.entries(recipe?.ports || spec.ports || {})) {
      if (faceNames.has(key) && !showPorts) continue;
      obj.localToWorld(position.set(...port.at));
      proj.copy(screenPoint(position, activeCamera));
      if (proj.z < -1 || proj.z > 1 || proj.x < bounds.left || proj.x > bounds.right || proj.y < bounds.top || proj.y > bounds.bottom) continue;
      outward.set(...port.dir).transformDirection(obj.matrixWorld);
      const toCamera = onKit ? new THREE.Vector3(0, 0, 1) : camera.position.clone().sub(position).normalize();
      if (outward.dot(toCamera) < -.12) continue;
      candidates.push({part:spec.id, key, label:port.label || key, pos:position.clone(), dir:outward.clone(),
        x:proj.x, y:proj.y});
    }
  }
  return candidates;
}
function nearestPort(event) {
  const r = stage.getBoundingClientRect();
  let best = 16, hit = null;
  for (const p of projectedPorts()) {
    const distance = Math.hypot(p.x - (event.clientX - r.left), p.y - (event.clientY - r.top));
    if (distance < best) { best = distance; hit = p; }
  }
  return hit;
}
function updatePortUI() {
  if (!selectedPort && !showPorts) { portTip.hidden = true; portMarker.visible = false; return; }
  const ports = projectedPorts();
  if (showPorts) {
    portDots.innerHTML = ports.map(p => `<span style="left:${p.x}px;top:${p.y}px"></span>`).join("");
  }
  const port = selectedPort && ports.find(p => p.part === selectedPort.part && p.key === selectedPort.key);
  portTip.hidden = !port;
  portMarker.visible = !!port;
  if (!port) return;
  portTip.textContent = port.label;
  portTip.style.maxWidth = "150px";
  const bounds = SPEC.steps[step].kit ? {left:0, top:0, right:frameWidth, bottom:frameHeight} : area;
  portTip.style.left = `${clamp(port.x + 8, bounds.left, bounds.right - portTip.offsetWidth)}px`;
  portTip.style.top = `${clamp(port.y - portTip.offsetHeight - 7, bounds.top, bounds.bottom - portTip.offsetHeight)}px`;
  portMarker.position.copy(port.pos).addScaledVector(port.dir, .05);
  portMarker.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), port.dir);
  portMarker.scale.setScalar(SPEC.steps[step].kit ? 4 : Math.max(.35, port.pos.distanceTo(camera.position) * .009));
}
portBtn.onclick = () => {
  showPorts = !showPorts;
  portBtn.setAttribute("aria-pressed", showPorts);
  portDots.hidden = !showPorts;
  if (!showPorts) portDots.replaceChildren();
  labelsDirty = true;
};
stage.addEventListener("pointerdown", e => { downPoint = [e.clientX, e.clientY]; });
stage.addEventListener("pointermove", e => {
  if (e.buttons || pinnedPort || e.pointerType === "touch") return;
  const hit = nearestPort(e);
  if (hit?.key !== selectedPort?.key || hit?.part !== selectedPort?.part) labelsDirty = true;
  selectedPort = hit;
  stage.style.cursor = selectedPort ? "crosshair" : "";
});
stage.addEventListener("pointerleave", () => {
  if (!pinnedPort && selectedPort) { selectedPort = null; labelsDirty = true; }
});
stage.addEventListener("pointerup", e => {
  if (downPoint && Math.hypot(e.clientX - downPoint[0], e.clientY - downPoint[1]) < 7) {
    const hit = nearestPort(e);
    const repeat = pinnedPort && hit?.key === selectedPort?.key && hit?.part === selectedPort?.part;
    selectedPort = repeat ? null : hit;
    pinnedPort = !!selectedPort;
    labelsDirty = true;
  }
  downPoint = null;
});

function tick(now) {
  let moving = false;
  for (const a of anim) {
    const t = THREE.MathUtils.clamp((now - a.t0) / a.dur, 0, 1);
    a.obj.position.lerpVectors(a.from, a.to, ease(t));
    a.obj.quaternion.slerpQuaternions(a.qFrom, a.qTo, ease(t));
    if (a.reveal) setOpacity(a.obj, faded(a.opacity) * Math.min(1, t * 1.45));
    if (t < 1) moving = true;
  }
  if (anim.length) {
    labelsDirty = true;
    scene.updateMatrixWorld(true);
    for (const update of movingExtras) update();
    if (!moving) { anim = []; placeShadows(); }
  }
  if (camT0) {
    const t = Math.min(1, (now - camT0) / 900);
    const e = ease(t), lerp = THREE.MathUtils.lerp;
    cameraPose({
      position:camFrom.position.clone().lerp(camTo.position, e),
      target:camFrom.target.clone().lerp(camTo.target, e),
      fov:lerp(camFrom.fov, camTo.fov, e),
      x:lerp(camFrom.x, camTo.x, e), y:lerp(camFrom.y, camTo.y, e)
    });
    if (t >= 1) camT0 = 0;
  }
  for (const e of extras) {
    if (!e.userData.spin) continue;
    e.rotation.y += e.userData.spin * .02;
    labelsDirty = true;
  }
  const onKit = SPEC.steps[step].kit;
  if (!onKit) controls.update();
  requestAnimationFrame(tick);
  if (!labelsDirty) return;
  camera.updateMatrixWorld();
  scene.updateMatrixWorld(true);
  updatePortUI();
  if (onKit) renderer.render(scene, kitCamera);
  else if (area) {
    renderer.clear();
    renderer.setScissor(area.left, frameHeight - area.bottom, area.right - area.left, area.bottom - area.top);
    renderer.setScissorTest(true);
    renderer.render(scene, camera);
    renderer.setScissorTest(false);
    drawGizmo();
    placeCallouts();
  }
  labelsDirty = false;
  window.__guideReady = true;
}
const startFromHash = location.hash.match(/step-(\d+)/);
const start = !EMBED && startFromHash ? Number(startFromHash[1]) - 1 : SPEC.start || 0;
controls.addEventListener("change", () => { labelsDirty = true; });
const resizeObserver = new ResizeObserver(() => resize());
resizeObserver.observe(app);
resizeObserver.observe(sidebar);
const themeObserver = new MutationObserver(() => { applyTheme(); labelsDirty = true; });
for (const el of [root, document.body]) themeObserver.observe(el, {attributes:true, attributeFilter:["data-theme"]});
themeQuery.addEventListener("change", () => { applyTheme(); labelsDirty = true; });
applyTheme();
go(start);
requestAnimationFrame(tick);
