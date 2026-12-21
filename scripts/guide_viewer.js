const {THREE, OrbitControls, RoomEnvironment, RoundedBoxGeometry, STLExporter} = globalThis.__SUNDAY3D;
const SPEC = __SPEC__;
const EMBED = __EMBED__;
const D2R = Math.PI/180;
const app = document.getElementById("app"), stage = document.getElementById("stage"), labels = document.getElementById("labels");
const themeQuery = matchMedia("(prefers-color-scheme: dark)");
const root = document.documentElement;
const lighting = {
  light:{exposure:1.08, environment:1.15, ambient:1.18, floor:0xb8c9da, grid:0x738ca4, gridOpacity:.27, fade:.82, ghost:.2},
  dark:{exposure:1.27, environment:1.45, ambient:1.55, floor:0x4b596a, grid:0x94a9c0, gridOpacity:.24, fade:.90, ghost:0}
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

// The part in hand gets a bright outline. Its mesh layer is drawn flat into a mask, then the mask's edge is
// drawn over the picture, so the outline also shows where the part runs behind others.
const outlineMask = new THREE.WebGLRenderTarget(1, 1, {samples:4});
const outlineFlat = new THREE.MeshBasicMaterial({color:0xffffff, toneMapped:false, side:THREE.DoubleSide});
const outlineQuad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), new THREE.ShaderMaterial({
  uniforms:{mask:{value:outlineMask.texture}, texel:{value:new THREE.Vector2()}, color:{value:new THREE.Color()}},
  vertexShader:"varying vec2 at; void main() { at = uv; gl_Position = vec4(position.xy, 0., 1.); }",
  fragmentShader:`uniform sampler2D mask; uniform vec2 texel; uniform vec3 color; varying vec2 at;
    void main() {
      float edge = 0.;
      for (int i = 0; i < 16; i++) {
        float a = float(i) * .7854, r = i < 8 ? 2.4 : 1.2;
        edge = max(edge, texture2D(mask, at + vec2(cos(a), sin(a)) * r * texel).r);
      }
      gl_FragColor = vec4(color, edge * (1. - texture2D(mask, at).r));
    }`,
  transparent:true, depthTest:false, depthWrite:false}));
outlineQuad.frustumCulled = false;
const outlineScene = new THREE.Scene();
outlineScene.add(outlineQuad);
function drawOutline() {
  if (!Object.values(parts).some(part => part.accent && part.obj.visible)) return;
  const ratio = renderer.getPixelRatio(), auto = renderer.shadowMap.autoUpdate;
  const width = Math.round(frameWidth * ratio), height = Math.round(frameHeight * ratio);
  if (outlineMask.width !== width || outlineMask.height !== height) outlineMask.setSize(width, height);
  const {texel, color} = outlineQuad.material.uniforms;
  texel.value.set(ratio / width, ratio / height);
  color.value.setStyle(ACCENT[root.dataset.guideTheme] || ACCENT.light, THREE.LinearSRGBColorSpace);
  camera.layers.set(1);
  scene.overrideMaterial = outlineFlat;
  renderer.shadowMap.autoUpdate = false;
  renderer.setRenderTarget(outlineMask);
  renderer.clear();
  renderer.render(scene, camera);
  renderer.setRenderTarget(null);
  renderer.shadowMap.autoUpdate = auto;
  scene.overrideMaterial = null;
  camera.layers.set(0);
  renderer.autoClear = false;
  renderer.render(outlineScene, camera);
  renderer.autoClear = true;
}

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
  for (const part of Object.values(parts)) {
    const {obj, opacity} = part;
    obj.traverse(o => {
      for (const m of eachMaterial(o)) if (m.isMeshPhysicalMaterial) m.envMapIntensity = theme.environment;
    });
    if (opacity !== undefined && !SPEC.steps[step]?.kit && !anim.some(a => a.obj === obj && a.reveal)) {
      setOpacity(obj, restOpacity(part));
      setFinish(part);
    }
  }
}
const presets = {
  soldermask_green:["#154828", .15, .51], soldermask_black:["#25272c", .12, .55],
  soldermask_blue:["#234581", .17, .5], soldermask_red:["#8b2634", .17, .5], soldermask_purple:["#5d3975", .18, .51],
  fr4_edge:["#756657", .03, .77], gold:["#dbac4e", .72, .31], tin:["#aeb8c1", .77, .34],
  steel:["#a4b1c0", .82, .25], steel_brushed:["#b6bec7", .76, .35], steel_black:["#485261", .8, .36],
  aluminium:["#9faaba", .68, .35],
  copper:["#c77950", .69, .33], plastic_black:["#252832", .03, .52], plastic_white:["#e7e4d9", .02, .51],
  plastic_grey:["#646c76", .06, .53], rubber:["#242730", .01, .86], glass:["#78a7d2", .18, .08, .43, .94],
  glass_coated:["#a575dc", .54, .13, .53, .85], oled_glass:["#151b25", .18, .36, 1, .25],
  oled_active:["#1d3043", .23, .33, 1, .34], pla_red:["#b33132", .02, .62], pla_grey:["#747f8e", .02, .63],
  pla_white:["#b8bcc0", .01, .63], pla_black:["#292727", .05, .57], pla_purple:["#ba79e0", .03, .37],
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
    // Tin end caps share the ceramic body's end planes.
    polygonOffset:value === "tin", polygonOffsetFactor:-1, polygonOffsetUnits:-1,
    clearcoat, clearcoatRoughness:.22});
}
function cyl(r, h, color, seg=32) { return new THREE.Mesh(new THREE.CylinderGeometry(r, r, h, seg), mat(color)); }
function boxm(s, color) { return new THREE.Mesh(new THREE.BoxGeometry(s[0], s[1], s[2]), mat(color)); }
function textSprite(text, color="#1f2328", px=48) {
  const c = document.createElement("canvas"), g = c.getContext("2d"); g.font = `bold ${px}px Segoe UI, sans-serif`;
  c.width = Math.ceil(g.measureText(text).width)+16; c.height = px+16; g.font = `bold ${px}px Segoe UI, sans-serif`;
  g.textBaseline = "middle";
  // A contrasting rim keeps pad names readable on gold, green and white alike.
  g.lineJoin = "round"; g.lineWidth = 8;
  g.strokeStyle = new THREE.Color(color).getHSL({}).l > .5 ? "#14202c" : "#f4f7fa"; g.strokeText(text, 8, c.height/2);
  g.fillStyle = color; g.fillText(text, 8, c.height/2);
  const s = new THREE.Sprite(new THREE.SpriteMaterial({map:new THREE.CanvasTexture(c), transparent:true, depthTest:false}));
  s.scale.set(c.width/c.height*4, 4, 1); return s;
}
function outline(points, Shape = THREE.Shape) {
  const vertices = points.map(p => new THREE.Vector2(...p));
  // r160 only rewinds holes when it also reverses the outer boundary.
  // Give both windings explicitly, including boards drawn from the back.
  if (THREE.ShapeUtils.isClockWise(vertices) !== (Shape === THREE.Shape)) vertices.reverse();
  const shape = new Shape(vertices);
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
  const palette = {copper:"#30343b", mask:"#363942", silk:"#faf9f0", pad:"#dea948", hole:"#202831"};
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
        // At sub-mm sizes browsers round font metrics to whole CSS pixels.
        // Typeset at canvas resolution, then scale the glyphs back to mm.
        c.scale(1 / scale, 1 / scale);
        c.font = `bold ${op.size * scale * 1.18}px "Segoe UI", sans-serif`;
        c.textAlign = op.align || "center";
        c.textBaseline = op.baseline || "middle";
        const lines = op.text.split("\n");
        const base = op.baseline === "bottom" ? lines.length - 1 : 0;
        lines.forEach((text, i) => c.fillText(text, 0, (i - base) * op.size * scale * 1.3,
          (op.max_width || w) * scale));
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
    circle.absarc(x, y, r, 0, 2 * Math.PI, false);
    shape.holes.push(circle);
  }
  const bevel = p.bevel || 0;
  const geo = new THREE.ExtrudeGeometry(shape, {depth:p.depth, bevelEnabled:bevel > 0,
    bevelThickness:bevel, bevelSize:bevel, bevelSegments:2, curveSegments:16});
  if (p.mat === "carbon_fibre") {
    // The weave is a finish. Use surface UVs, never extra laminate solids.
    const c = document.createElement("canvas");
    c.width = c.height = 64;
    const ctx = c.getContext("2d");
    for (let i=0; i<4; i++) for (let j=0; j<4; j++) {
      const x=i*16, y=j*16, over=(i+j)%4 < 2;
      const band=ctx.createLinearGradient(x,y,x+(over?16:0),y+(over?0:16));
      band.addColorStop(0, "#20252d");
      band.addColorStop(.55, over ? "#363e47" : "#2a3038");
      band.addColorStop(1, "#20252d");
      ctx.fillStyle=band;
      ctx.fillRect(x,y,16,16);
    }
    const map=canvasTexture(c);
    map.wrapS=map.wrapT=THREE.RepeatWrapping;
    map.repeat.setScalar(1 / p.depth);
    map.rotation=Math.PI / 4;
    return new THREE.Mesh(geo, [mat("#ffffff", {map, roughness:.46, clearcoat:.28}),
      mat("#59616b", {roughness:.78, metalness:0})]);
  }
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
    // Contiguous batches prevent a draw call per castellation.
    const laminate = [], barrels = [];
    for (let i = rim.start; i < rim.start + rim.count; i += 3) {
      const isPlate = p.plated.some(([x, y, r]) => [i, i + 1, i + 2].every(j =>
        Math.abs(Math.hypot(position.getX(j) - x, position.getY(j) - y) - r) < .004));
      (isPlate ? barrels : laminate).push(i, i + 1, i + 2);
    }
    const indices = Array.from({length:rim.start}, (_, i) => i);
    geo.setIndex(indices.concat(laminate, barrels));
    geo.addGroup(rim.start, laminate.length, 1);
    geo.addGroup(rim.start + laminate.length, barrels.length, plateIndex);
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
  const boundary = new Set(), splits = [];
  let start = 0;
  const simplified = face.map(loop => {
    loop.forEach((_, i) => boundary.add(key(start + i, start + (i + 1) % loop.length)));
    const indices = loop.map((_, i) => i);
    // A flat ear has no area, but the adjoining wall still needs its boundary vertices.
    let keep = indices.filter(i => {
      const p = loop[(i + loop.length - 1) % loop.length], q = loop[i], r = loop[(i + 1) % loop.length];
      const between = (q[u] - p[u]) * (q[u] - r[u]) + (q[v] - p[v]) * (q[v] - r[v]) < 0;
      return !between || Math.abs(area(p, q, r)) >= 1e-8;
    });
    if (keep.length < 3) keep = indices;
    for (const [i, from] of keep.entries()) {
      const to = keep[(i + 1) % keep.length];
      const chain = [start + from];
      for (let j = (from + 1) % loop.length; j !== to; j = (j + 1) % loop.length) chain.push(start + j);
      if (chain.length > 1) splits.push([...chain, start + to]);
    }
    const result = keep.map(i => start + i);
    start += loop.length;
    return result;
  });
  const indices = simplified.flat();
  // Earcut can skip boundary vertices when its horizontal hole bridge follows an edge.
  for (const tilt of [0, .371, -.371, .127, -.681, 1.07]) {
    const loops = simplified.map(loop => loop.map(i => {
      const p = points[i];
      return new THREE.Vector2(p[u] + tilt * p[v], p[v] - tilt * p[u]);
    }));
    const triangles = THREE.ShapeUtils.triangulateShape(loops[0], loops.slice(1)).map(t => t.map(i => indices[i]));
    for (const chain of splits) {
      const a = chain[0], b = chain.at(-1);
      const index = triangles.findIndex(t => t.includes(a) && t.includes(b));
      if (index === -1) break;
      const tip = triangles[index].find(i => i !== a && i !== b);
      triangles.splice(index, 1, ...chain.slice(1).map((vertex, i) => [chain[i], vertex, tip]));
    }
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
  if (p.physical_mesh) {
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.Float32BufferAttribute(p.physical_mesh.positions, 3));
    geometry.setIndex(p.physical_mesh.indices);
    const meshGeometry = p.t === "solid" || p.t === "box" || p.t === "extrude"
      ? geometry.toNonIndexed() : geometry;
    meshGeometry.computeVertexNormals();
    if (p.t === "lathe" && p.rim) {
      // The equator has the only constant-radius strip. Give that strip
      // its own radial normals without smoothing across the optical edge.
      const flat = meshGeometry.toNonIndexed(), {position, normal} = flat.attributes;
      const radius = Math.max(...p.profile.map(([r]) => r));
      const onRim = i => Math.abs(Math.hypot(position.getX(i), position.getZ(i)) - radius) < 1e-5;
      const glass = [], edge = [];
      for (let i=0; i<position.count; i+=3) {
        const rim = onRim(i) && onRim(i+1) && onRim(i+2);
        (rim ? edge : glass).push(i, i+1, i+2);
        if (rim) for (let j=i; j<i+3; j++) normal.setXYZ(j, position.getX(j)/radius, 0, position.getZ(j)/radius);
      }
      flat.setIndex(glass.concat(edge));
      flat.addGroup(0, glass.length, 0);
      flat.addGroup(glass.length, edge.length, 1);
      return new THREE.Mesh(flat, [pieceMaterial(p.mat), pieceMaterial(p.rim)]);
    }
    return new THREE.Mesh(meshGeometry, pieceMaterial(p.mat));
  }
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
    const batches = new Map();
    for (const p of recipe.pieces) {
      // Equal packages and repeated contacts share one GPU buffer and draw.
      // Keep the printable mesh, textures and transparent layers independent.
      if (!recipe.printable && p.t === "box" && !p.name && !p.repeat?.polar &&
          (p.mat?.alpha ?? presets[p.mat]?.[3] ?? 1) === 1) {
        const key = JSON.stringify([p.size, p.radius, p.mat]);
        if (!batches.has(key)) batches.set(key, []);
        batches.get(key).push(p);
        continue;
      }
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
    for (const boxes of batches.values()) {
      const source = pieceMesh(boxes[0], []);
      const count = boxes.reduce((n, p) => n + (p.repeat?.linear || 1), 0);
      const mesh = count === 1 ? source : new THREE.InstancedMesh(source.geometry, source.material, count);
      mesh.name = boxes[0].name || "box";
      mesh.castShadow = mesh.receiveShadow = true;
      let i = 0;
      for (const p of boxes) {
        source.rotation.set(...p.rot.map(a => a * D2R));
        source.position.set(...p.at);
        const repeat = p.repeat;
        for (let j=0; j<(repeat?.linear || 1); j++) {
          if (j) source.position.add(new THREE.Vector3(...repeat.step));
          source.updateMatrix();
          if (mesh.isInstancedMesh) mesh.setMatrixAt(i++, source.matrix);
        }
      }
      root.add(mesh);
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

function cableMesh(recipe, end) {
  // Dress loose USB cable into a coil and show only the working end in a joint close-up.
  // Keep plug sizes and the seated end's anchor in the original model coordinates.
  const [jacket, ...plugs] = recipe.pieces;
  if (jacket?.t !== "tube" || !plugs.length || end === "both") return recipeMesh(recipe);
  const [first, last] = [jacket.path[0], jacket.path.at(-1)];
  const length = jacket.path.slice(1).reduce((sum, p, i) =>
    sum + Math.hypot(...p.map((v, j) => v - jacket.path[i][j])), 0);
  let path, selected;
  if (end) {
    const start = end === "end_2" ? last : first;
    const sign = end === "end_2" ? 1 : -1;
    path = [start, [start[0], start[1], start[2] + 8], [start[0] + sign * 4, start[1], start[2] + 24]];
    selected = plugs.filter(p => Math.abs(p.at[0] - start[0]) < Math.abs(first[0] - last[0]) / 2);
    const tube = {...jacket, path, mat:{color:"#657c96", rough:.58}};
    delete tube.physical_mesh;
    const made = recipeMesh({...recipe, pieces:[tube, ...selected]});
    made.userData.cut = path.at(-1);
    return made;
  } else {
    const turns = Math.max(1, Math.round(length / 140)), r = length / (turns * Math.PI * 2);
    path = Array.from({length: turns * 24 + 1}, (_, i) => {
      const a = i * Math.PI / 12;
      return [r * Math.cos(a), jacket.r * (a / Math.PI), r * Math.sin(a)];
    });
    const tip = path.at(-1);
    path.push([tip[0] + 5, tip[1], 5], [tip[0] + 12, tip[1], 0]);
    selected = plugs.map(p => {
      const host = Math.abs(p.at[0] - last[0]) < Math.abs(p.at[0] - first[0]);
      return {...p, at:[host ? tip[0] + 12 : r, host ? tip[1] : 0, p.at[2]]};
    });
  }
  const tube = {...jacket, path, mat:{color:"#657c96", rough:.58}};
  delete tube.physical_mesh;
  return recipeMesh({...recipe, pieces:[tube, ...selected]});
}
function wireColors(id) {
  return [...new Set(SPEC.steps.flatMap(st => st.connect || []).filter(w => w.cable === id).map(w => w.color).filter(Boolean))];
}
function jumperBundle(recipe, colors) {
  // One lead per colour the wiring steps use, coiled together so four long leads stay close to the boards.
  const g = new THREE.Group(), span = recipe.ports.end_1.at[0], radius = (span * Math.PI - 24) / Math.PI / 2;
  colors.forEach((color, i) => {
    const x = 2 + i * 2.8, r = radius - i * 1.6;
    const path = [[-x, 0, 0], ...Array.from({length:25}, (_, k) => {
      const a = Math.PI * (.08 + 1.84 * k / 24);
      return [r * Math.sin(a), 1.4 * k / 24, 12 + radius - r * Math.cos(a)];
    }), [x, 0, 0]];
    g.add(recipeMesh({...recipe, pieces:recipe.pieces.map(piece => piece.t === "tube" ? {...piece, physical_mesh:undefined, path, mat:{color, rough:.58}} :
      {...piece, at:[Math.sign(piece.at[0]) * x, piece.at[1], piece.at[2]]})}));
  });
  return g;
}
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
        const t = textSprite(pad.name, "#ffffff", 40); t.material.depthTest = true; t.scale.multiplyScalar(.45); t.position.set(pad.at[0], (s[1]||1.6)/2+2.2, pad.at[1]); g.add(t); }
      if (p.arrow) { const ar = new THREE.Mesh(new THREE.ConeGeometry(2.5, 6, 3), mat("#ffffff")); ar.rotation.x = -Math.PI/2; ar.position.set(0,(s[1]||1.6)/2+.5,-s[2]*.3); g.add(ar); }
      break; }
    case "camera": { const body = boxm(s, col||"#2b2b2b"); const lens = cyl(s[0]*.32, s[2]*.5, "#111"); lens.rotation.x = Math.PI/2; lens.position.z = -s[2]*.7;
      const glass = cyl(s[0]*.22, .5, "#3b82f6"); glass.rotation.x = Math.PI/2; glass.position.z = -s[2]*.96; g.add(body, lens, glass); break; }
    case "battery": { g.add(boxm(s, col||"#3b4a6b")); const t = textSprite(p.text||"", "#ffffff", 40); t.material.depthTest = true; t.position.y = s[1]/2+3; t.scale.multiplyScalar(.6); g.add(t); break; }
    case "phone": { g.add(boxm(s, "#1f2328")); const scr = boxm([s[0]*.9, .3, s[2]*.92], "#0b3d91"); scr.position.y = s[1]/2+.2; g.add(scr); break; }
    case "model": {
      const recipe = modelFor(p);
      if (recipe?.family === "usb_cable") {
        g.userData.cableMeshes = new Map();
        for (const end of ["", "end_1", "end_2", "both"]) {
          const mesh = cableMesh(recipe, end);
          const bounds = new THREE.Box3().setFromObject(mesh);
          g.userData.cableMeshes.set(end, {mesh, bounds});
          if (!end) g.add(mesh);
        }
      } else if (recipe?.family === "jumper_wire" && wireColors(p.id).length > 1) {
        g.add(jumperBundle(recipe, wireColors(p.id)));
      } else if (recipe) g.add(recipeMesh(recipe));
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
for (const p of [...SPEC.parts, ...(SPEC.bench_parts || [])]) {
  parts[p.id] = {spec:p, obj:build(p)};
  if (p.group) (groups[p.group] ||= []).push(p.id);
}
const expand = refs => (refs||[]).flatMap(r => groups[r] || [r]);
const couponFor = st => [...expand(st.add), ...st._visual.bench].map(id => ({id, form:modelFor(parts[id].spec)?.measurement_form}))
  .find(p => p.form?.measurements?.length);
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
// White prints fade into a light background sooner than into a dark one.
const restOpacity = part => part.seeThrough ? part.seeThrough + theme.ghost : faded(part.opacity);
const ACCENT = {dark:"#4cc3ff", light:"#0072ad"};
const isPrinted = part => !!modelFor(part.spec)?.printable;
function setFinish(part) {
  // Boards and bought parts keep their real colours: an outline marks the part in hand. Plain printed parts
  // also take a tint, because several identical prints meet in one joint. Built parts step back.
  const {obj, accent, muted} = part, printed = isPrinted(part);
  const blue = new THREE.Color(ACCENT[root.dataset.guideTheme] || ACCENT.light);
  obj.traverse(o => {
    if (o.isMesh) o.layers[accent ? "enable" : "disable"](1);
    for (const material of eachMaterial(o)) {
      if (!material.emissive || o.userData.decal) continue;
      material.userData.guideColor ??= material.color.getHex();
      material.color.setHex(material.userData.guideColor);
      if (accent && printed) material.color.lerp(blue, .6);
      if (muted) {
        const gray = material.color.getHSL({}).l;
        material.color.lerp(new THREE.Color().setHSL(.6, .1, gray * .62), printed ? muted : muted * .4);
      }
      if (part.seeThrough && printed && theme.ghost) material.color.lerp(new THREE.Color(theme.grid), .7);
    }
  });
}

function cableEnd(obj, end = "") {
  const variants = obj.userData.cableMeshes;
  if (!variants || obj.userData.cableEnd === end) return;
  const variant = variants.get(end) || variants.get("");
  obj.clear().add(variant.mesh);
  obj.userData.cableEnd = end;
  obj.userData.bounds = variant.bounds;
  delete obj.userData.corners;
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
function plugPieces(cable) {
  // The socket shell at end 1 of the lead's own model, moved so its mouth is the origin.
  const end = cable?.family === "jumper_wire" && cable.ports?.end_1?.at;
  if (!end) return null;
  return cable.pieces.filter(p => p.t !== "tube" && p.at[0] > 0)
    .map(p => ({...p, at:p.at.map((v, i) => v - end[i])}));
}
function breakMark(at, radius) {
  // The drafting sign for "cut short here": the wire goes on outside the picture.
  const c = document.createElement("canvas"), g = c.getContext("2d");
  c.width = c.height = 64;
  g.lineCap = "round";
  for (const [color, width] of [["#14202c", 15], ["#ffffff", 8]]) {
    g.strokeStyle = color; g.lineWidth = width;
    for (const x of [18, 36]) { g.beginPath(); g.moveTo(x, 50); g.lineTo(x + 10, 14); g.stroke(); }
  }
  const mark = addExtra(new THREE.Sprite(new THREE.SpriteMaterial({map:canvasTexture(c), toneMapped:false})));
  mark.scale.setScalar(Math.max(4, radius * 7));
  mark.position.copy(at);
  mark.renderOrder = 12;
  mark.userData.settled = true;
  return mark;
}
function addTube(points, radius, color) {
  const mesh = addExtra(new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(points), 72, radius, 10),
    mat(color || "#d1242f", {roughness:.61})));
  mesh.userData.wirePoints = points.filter((_, i) => i % 3 === 0 || i === points.length - 1);
  mesh.userData.settled = true;
  return mesh;
}
function addWire(w) {
  // An authored path, such as a light ray.
  const mesh = addTube(new THREE.CatmullRomCurve3(w.points.map(p => new THREE.Vector3(...resolvePt(p)))).getSpacedPoints(48),
    w.radius ?? .7, w.color);
  mesh.userData.framed = true;
  return w.label ? {at:mesh.userData.wirePoints.at(mesh.userData.wirePoints.length >> 1).toArray(), text:w.label} : null;
}
function addLead(lead, visible) {
  // The path comes checked from scripts/wiring.py. Only its length is cut here, with a break mark, when one end is out of view.
  const seen = {from:visible.has(refId(lead.from)), to:lead.to === null || visible.has(refId(lead.to))};
  if (!seen.from && !seen.to || lead.to === null && !seen.from) return null;
  // A load picture isolates the part under load, so a wire to somewhere else only distracts.
  if (seen.from !== seen.to && SPEC.steps[step].physics) return null;
  let path = lead.path.map(p => new THREE.Vector3(...p)), cut = null;
  if (seen.from !== seen.to) {
    if (!seen.from) path.reverse();
    const near = parts[refId(seen.from ? lead.from : lead.to)].obj, total = new THREE.CatmullRomCurve3(path).getLength();
    const exits = lead.via.filter(([id]) => visible.has(id)).map(([, share]) => (seen.from ? share : 1 - share) * total + 14);
    const keep = Math.max(clamp(extent(near.userData.bounds) * .5, 14, 34), ...exits);
    if (keep < total * .85) {
      path = path.slice(0, Math.max(3, Math.ceil(keep / total * path.length)));
      // Just past the end, so the wire itself does not hide the mark.
      const end = path.at(-1), beyond = end.clone().sub(path.at(-2)).normalize().multiplyScalar(lead.radius * 2);
      cut = {at:end.clone().add(beyond), to:seen.from ? lead.to : lead.from, near:seen.from ? lead.from : lead.to};
      breakMark(cut.at, lead.radius);
    }
  }
  const mesh = addTube(path, lead.radius, lead.color), shell = plugPieces(parts[lead.cable] && modelFor(parts[lead.cable].spec));
  mesh.userData.framed = lead.now;
  for (const plug of lead.plugs) {
    if (!shell || !seen[plug.end]) continue;
    const socket = addExtra(recipeMesh({...modelFor(parts[lead.cable].spec), pieces:shell}));
    // The shell's mouth faces -Z in its model. Turn it to face the pin, or the free end of a loose lead.
    socket.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), new THREE.Vector3(...plug.dir));
    socket.position.set(...plug.at);
    socket.userData.settled = true;
    mesh.userData.wirePoints.push(new THREE.Vector3(...plug.at));
  }
  for (const end of ["from", "to"]) {
    if (!seen[end] || !lead[end] || lead.soldered !== end && lead.soldered !== "both") continue;
    const bead = addExtra(new THREE.Mesh(new THREE.SphereGeometry(Math.max(.75, lead.radius * 1.5), 20, 12), pieceMaterial("tin")));
    bead.scale.y = .6;
    bead.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), portDirection(lead[end]));
    bead.position.copy(anchorWorld(lead[end]));
    bead.userData.settled = true;
  }
  return cut;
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
function turnArrow(center, axis, radius, sweep, color) {
  // The arc covers exactly the angle the part turns, anticlockwise about the axis.
  const arrow = new THREE.Group(), tube = radius * .035;
  const material = new THREE.MeshBasicMaterial({color, transparent:true, depthTest:false, depthWrite:false, toneMapped:false});
  const tip = new THREE.Mesh(new THREE.ConeGeometry(tube * 3.2, tube * 9, 16), material);
  tip.position.set(radius * Math.cos(sweep), radius * Math.sin(sweep), 0);
  tip.rotation.z = sweep;
  arrow.add(new THREE.Mesh(new THREE.TorusGeometry(radius, tube, 8, 48, sweep), material), tip);
  arrow.children.forEach(o => { o.renderOrder = 10; });
  arrow.position.copy(center);
  arrow.userData.turn = {axis, sweep};
  faceTurn(arrow, new THREE.Vector3(0, 1, 0));
  return arrow;
}
function faceTurn(arrow, toward) {
  // Put the middle of the arc on the side nearest the reader.
  const {axis, sweep} = arrow.userData.turn;
  arrow.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), axis);
  const local = toward.clone().applyQuaternion(arrow.quaternion.clone().invert());
  arrow.quaternion.multiply(new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 0, 1), Math.atan2(local.y, local.x) - sweep / 2));
}
const MOVE_COLOR = "#f59e0b";
function moveArrow(dir, start, length) {
  const arrow = addExtra(directionArrow(dir, length, MOVE_COLOR)), tip = start.clone().addScaledVector(dir, length);
  arrow.position.copy(start);
  Object.assign(arrow.userData, {wirePoints:[start, start.clone().lerp(tip, .5), tip], move:dir});
  return arrow;
}
function addMoves(st, {visible, emphasis}, joints, before, stagedMoves) {
  // Amber arrows show the path the solver checked: each new part travels along its mate.
  const mates = new Map(), staged = new Set((st.stage || []).map(s => s.part));
  for (const mate of st.mates || []) if (!mates.has(mate.part)) mates.set(mate.part, mate);
  // Lowering one part onto several others moves that part. The ones it lands on stay put.
  const carried = new Set([...mates.values()].filter(m => st.insert_dir?.[refId(m.to)] &&
    (!st.insert_dir[m.part] || st.insert_together?.includes(m.part))).map(m => m.part));
  const explode = new THREE.Vector3(...(st.explode || [0, 40, 0]));
  const loose = joints.length || st.stage?.length || [...visible].every(id => emphasis.has(id)) ? [] : expand(st.add);
  const ids = [...new Set([...mates.keys(), ...Object.keys(st.insert_dir || {}), ...loose])]
    .filter(id => visible.has(id) && emphasis.has(id) && !carried.has(id));
  const moves = [];
  for (const id of ids.length > 9 ? [] : ids) {
    if (staged.has(id) || ["retention_cord", "sight_marker", "marker", "schematic_screen_image"].includes(modelFor(parts[id].spec)?.family)) continue;   // threaded by hand, or only a mark
    const {obj} = parts[id], mate = mates.get(id), old = before[id];
    const box = new THREE.Box3().setFromPoints(partCorners(obj).map(p => p.clone().applyMatrix4(obj.matrixWorld)));
    const center = box.getCenter(new THREE.Vector3()), size = box.getSize(new THREE.Vector3());
    const given = st.insert_dir?.[id] || parts[id].spec.insert_dir;
    if (old && !given && obj.position.distanceTo(old.position) < 1) {
      const turn = obj.quaternion.clone().multiply(old.quaternion.clone().invert());
      if (turn.w < 0) turn.set(-turn.x, -turn.y, -turn.z, -turn.w);
      const axis = new THREE.Vector3(turn.x, turn.y, turn.z);
      if (axis.length() < .04) continue;
      const arrow = addExtra(turnArrow(center, axis.normalize(), Math.max(size.x, size.y, size.z) * .62, 2 * Math.acos(turn.w), MOVE_COLOR));
      arrow.userData.wirePoints = corners(new THREE.Box3().setFromObject(arrow));
      continue;
    }
    const dir = given ? new THREE.Vector3(...given) : mate ? portDirection(mate.to).negate() : explode.clone().negate();
    if (!dir.lengthSq()) continue;
    dir.normalize();
    const along = Math.abs(dir.x) * size.x + Math.abs(dir.y) * size.y + Math.abs(dir.z) * size.z;
    const travel = st.insert_travel?.[id] || parts[id].spec.insert_travel || SPEC.insert_travel || (mate ? 10 : 40);
    const off = Math.max(Math.min(travel, along * 1.15), along * .6, size.length() * .2, 5);
    // Draw the part once more where it starts, so a still picture shows the move.
    const ghost = addExtra(obj.clone(true));
    ghost.visible = true;
    ghost.traverse(o => {
      o.layers.set(0);
      if (o.userData.decal || o.isSprite || o.isLine) o.visible = false;
      else if (o.isMesh) {
        o.castShadow = false;
        o.material = mat(ACCENT[root.dataset.guideTheme], {opacity:.24, transparent:true, depthWrite:false});
      }
    });
    ghost.position.addScaledVector(dir, -off);
    ghost.userData.ghost = {end:corners(box), start:corners(box).map(p => p.addScaledVector(dir, -off))};
    if (mate && !given) {
      // Start over the joint itself, not over the middle of a part that reaches far past it.
      const joint = anchorWorld(`${id}:${mate.port}`).sub(center);
      center.add(joint.addScaledVector(dir, -joint.dot(dir)));
    }
    const start = center.addScaledVector(dir, -along / 2 - off);
    moveArrow(dir, start, off);
    moves.push({dir, start});
  }
  moves.push(...stagedMoves);
  // Moves in different directions happen one after the other. Number them in the order the step lists them.
  const runs = [];
  for (const move of moves) {
    if (runs.at(-1)?.[0].dir.dot(move.dir) > .9) runs.at(-1).push(move);
    else runs.push([move]);
  }
  if (runs.length > 1) runs.forEach((run, i) => run.forEach(({start}) =>
    st._forceLabels.push({at:start.toArray(), text:String(i + 1), color:"move"})));
}
function addSpans(st) {
  // A dimension line beside the part: what the calipers measure in this step.
  for (const {part, axis = "x", text, side = 1} of st.spans || []) {
    const obj = parts[part]?.obj;
    if (!obj?.visible) continue;
    const {min, max} = obj.userData.bounds, size = max.clone().sub(min), center = min.clone().add(max).multiplyScalar(.5);
    const along = new THREE.Vector3(), off = new THREE.Vector3();
    along[axis] = 1;
    // Stand clear of the part across its next longest side.
    const other = ["x", "y", "z"].filter(a => a !== axis).reduce((a, b) => size[a] >= size[b] ? a : b);
    off[other] = side;
    const gap = Math.max(2, size.length() * .06), foot = center.clone().addScaledVector(off, size[other] / 2 + gap);
    const world = v => obj.localToWorld(v.clone());
    const [a, b] = [-.5, .5].map(t => world(foot.clone().addScaledVector(along, size[axis] * t)));
    const direction = b.clone().sub(a), length = direction.length(), middle = a.clone().lerp(b, .5);
    const material = new THREE.MeshBasicMaterial({color:ACCENT[root.dataset.guideTheme], depthTest:false, transparent:true, toneMapped:false});
    const bar = (p, q, r) => {
      const line = addExtra(new THREE.Mesh(new THREE.CylinderGeometry(r, r, p.distanceTo(q), 8), material.clone()));
      line.position.copy(p).lerp(q, .5);
      line.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), q.clone().sub(p).normalize());
      line.renderOrder = 11;
      line.userData.wirePoints = [p, q];
    };
    const thick = clamp(length * .012, .16, .5), tick = off.clone().multiplyScalar(gap * .8);
    if (length > .01) bar(a, b, thick);
    for (const t of [-.5, .5]) {
      const end = foot.clone().addScaledVector(along, size[axis] * t);
      bar(world(end.clone().add(tick)), world(end.clone().sub(tick)), thick);
    }
    st._forceLabels.push({at:middle.toArray(), text, color:"blue"});
  }
}
function spinArrow(at, dir) {
  // Arc lies flat; increasing angle is counter-clockwise seen from above. Mirror x for clockwise.
  const outer = new THREE.Group(), arc = new THREE.Group(), col = dir === "cw" ? "#1f6feb" : "#db2777", R = 14, A = Math.PI*1.4;
  arc.add(new THREE.Mesh(new THREE.TorusGeometry(R, .9, 8, 48, A), mat(col)));
  const tip = new THREE.Mesh(new THREE.ConeGeometry(2.4, 5, 16), mat(col)); tip.position.set(R*Math.cos(A), R*Math.sin(A), 0); tip.rotation.z = A; arc.add(tip);
  arc.rotation.x = -Math.PI/2; if (dir === "cw") arc.scale.x = -1; outer.add(arc);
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
  dot.setAttribute("aria-label", st.finish ? st.title : st.kit ? "What you need" : `Step ${i + 1 - kitOffset}: ${st.title || ""}`);
  dot.onclick = () => go(i);
  dots.append(dot);
});
function fitNavigation() {
  if (EMBED) {
    dots.hidden = true;
    counter.hidden = false;
    return;
  }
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
  const stepCount = SPEC.steps.filter(s => !s.finish).length - kitOffset;
  counter.textContent = SPEC.steps[step].kit ? "Parts" : SPEC.steps[step].finish ? SPEC.layout_only ? "Layout" : "Finished" : `${step + 1 - kitOffset} / ${stepCount}`;
  document.getElementById("prev").disabled = step === 0;
  document.getElementById("next").disabled = step === SPEC.steps.length - 1;
  fitNavigation();
  // The chat app shell passes this on, so the AI knows which page is open.
  dispatchEvent(new CustomEvent("guide-step", {detail:{page:step, text:spoken(SPEC.steps[step])}}));
}
addEventListener("guide-go", e => { if (e.detail.page !== step) go(e.detail.page); });
function stepState(i) {
  const shown = new Set();
  for (let k = 0; k <= i; k++) { for (const id of expand(SPEC.steps[k].add)) shown.add(id); for (const id of expand(SPEC.steps[k].remove)) shown.delete(id); }
  return shown;
}

const refId = ref => typeof ref === "string" && ref.split(":")[0];
function partPose(id, poses) {
  const {obj} = parts[id], pose = poses[id];
  return {
    position:pose?.position ? new THREE.Vector3(...pose.position) : obj.userData.home,
    quaternion:pose?.quaternion ? new THREE.Quaternion(...pose.quaternion).normalize() : obj.userData.homeQ
  };
}

function posedCorners(id, poses) {
  const {position, quaternion} = partPose(id, poses);
  return partCorners(parts[id].obj).map(point => point.clone().applyQuaternion(quaternion).add(position));
}

const posedBox = (id, poses) => new THREE.Box3().setFromPoints(posedCorners(id, poses));
const extent = box => box.getSize(new THREE.Vector3()).length();

function benchLayout(ids, visible, framed, poses) {
  if (!ids.length) return;
  const items = ids.map(id => {
    const {obj, spec} = parts[id], size = obj.userData.bounds.getSize(new THREE.Vector3());
    const normal = new THREE.Vector3();
    const axis = modelFor(spec)?.family === "glasses" ? "y" :
      ["x", "y", "z"].reduce((a, b) => size[a] <= size[b] ? a : b);
    normal[axis] = 1;
    const q = new THREE.Quaternion().setFromUnitVectors(normal, new THREE.Vector3(0, 1, 0));
    const box = new THREE.Box3().setFromPoints(partCorners(obj).map(p => p.clone().applyQuaternion(q)));
    return {id, q, box, size:box.getSize(new THREE.Vector3())};
  }).sort((a, b) => b.size.x * b.size.z - a.size.x * a.size.z);
  const gap = Math.max(2, ...items.map(item => Math.min(Math.max(item.size.x, item.size.z) * .15, 10)));
  const line = Math.max(...items.map(item => item.size.x + gap),
    Math.sqrt(items.reduce((sum, {size}) => sum + (size.x + gap) * (size.z + gap), 0)) * 1.28);
  let x = 0, z = 0, depth = 0, width = 0;
  for (const item of items) {
    if (x > 0 && x + item.size.x > line) { x = 0; z += depth + gap; depth = 0; }
    item.at = new THREE.Vector3(x, .05, z);
    x += item.size.x + gap;
    width = Math.max(width, x - gap);
    depth = Math.max(depth, item.size.z);
  }
  let origin = new THREE.Vector3(0, floorY, 0);
  if (!framed.isEmpty()) {
    // Lay loose parts beside the work, on the first side with a clear patch.
    const size = new THREE.Vector3(width, Math.max(...items.map(item => item.size.y)), z + depth);
    const {min, max} = framed, others = [...visible].map(id => posedBox(id, poses))
      .filter(box => extent(box) < 2 * extent(framed));
    const around = box => [[box.min.x, box.max.z + gap], [box.max.x + gap, box.min.z],
      [box.min.x, box.min.z - gap - size.z], [box.min.x - gap - size.x, box.min.z]];
    const all = others.reduce((sum, box) => sum.union(box), framed.clone());
    const spot = [...around({min, max}), ...around(all)].map(([x, z]) => new THREE.Vector3(x, min.y, z))
      .find(at => !others.some(box => box.intersectsBox(new THREE.Box3(at, at.clone().add(size)))));
    origin = spot;
  }
  for (const {id, q, box, at} of items) {
    poses[id] = {position:origin.clone().add(at).sub(box.min).toArray(), quaternion:q.toArray()};
    framed.union(posedBox(id, poses));
  }
}

function stageParts(st, poses) {
  // Hold loose parts in line with the joint they belong to, for this picture only. Returns the moves still to make.
  const at = (id, name) => {
    const {position, quaternion} = partPose(id, poses), port = portInfo(parts[id], name) || {at:[0, 0, 0], dir:[0, 1, 0]};
    return {point:new THREE.Vector3(...port.at).applyQuaternion(quaternion).add(position),
      dir:new THREE.Vector3(...port.dir).applyQuaternion(quaternion).normalize()};
  };
  return (st.stage || []).map(({part, port, to, gap = 12, twist = 0, seated}) => {
    const [target, name] = to.split(":"), seat = at(target, name), own = portInfo(parts[part], port) || {at:[0, 0, 0], dir:[0, -1, 0]};
    const q = new THREE.Quaternion().setFromAxisAngle(seat.dir, twist * D2R).multiply(
      new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(...own.dir).normalize(), seat.dir.clone().negate()));
    const point = seat.point.clone().addScaledVector(seat.dir, gap);
    poses[part] = {position:point.clone().sub(new THREE.Vector3(...own.at).applyQuaternion(q)).toArray(), quaternion:q.toArray()};
    return seated || gap < 3 ? null : {start:point, dir:seat.dir.clone().negate(), length:gap};
  }).filter(Boolean);
}

function sceneParts(st, shown, poses, joints) {
  // A board before its strip is soldered on stands in for the finished one.
  const replaced = new Set((st.stage || []).map(s => s.instead_of).filter(Boolean));
  shown = new Set([...shown].filter(id => !replaced.has(id)));
  const {subjects, fallback} = st._visual, context = st._visual.context.filter(id => !replaced.has(id));
  const staged = (st.stage || []).map(s => s.part);
  // Leads already soldered on are drawn on their board, so the coil they came from stays away.
  const loose = st._visual.bench.filter(id => !staged.includes(id) && !replaced.has(id) && !(st.leads && st._leads.some(w => w.cable === id)));
  const primary = new Set([...subjects.filter(id => shown.has(id)), ...staged, ...loose]);
  if (!primary.size && !context.length) for (const id of fallback) primary.add(id);
  // A fallback part that has not been placed yet gets the same temporary bench layout.
  const benchIds = [...primary].filter(id => !staged.includes(id) && (loose.includes(id) || !shown.has(id)));
  // A draft order has no mates to follow, so keep everything placed so far in the picture.
  const visible = new Set([...primary, ...context, ...(st.whole ? shown : [])].filter(id => !benchIds.includes(id)));
  const marker = id => parts[id].spec.category === "marker", full = id => extent(posedBox(id, poses));
  // A big part that arrives with the small one fitted to it is the setting, not the part in hand.
  const setting = id => (st.mates || []).some(m => refId(m.to) === id && m.part !== id && full(id) > 2 * full(m.part) &&
    !st.mates.some(own => own.part === id));
  const resting = new Set((st.stage || []).filter(s => s.seated).map(s => s.part));   // props and stand-ins, not the part in hand
  const emphasis = new Set([...expand(st.add), ...(st.mates || []).map(m => m.part), ...staged.filter(id => !resting.has(id))]
    .filter(id => visible.has(id) && !marker(id) && !setting(id)));
  if (!emphasis.size) for (const id of primary) if (visible.has(id) && !resting.has(id) && (!marker(id) || primary.size === 1)) emphasis.add(id);
  const core = new THREE.Box3().setFromPoints([...(st.wires || []).flatMap(w => (w.points || []).filter(Array.isArray)
    .map(p => new THREE.Vector3(...p))), ...[...emphasis].flatMap(id => posedCorners(id, poses))]);
  const framed = core.clone(), near = core.clone().expandByScalar(Math.max(10, extent(core)));
  const points = core.isEmpty() ? [] : [...emphasis].flatMap(id => posedCorners(id, poses));
  const frame = (box, own) => { framed.union(box); points.push(...own || corners(box)); };
  for (const id of visible) {
    if (emphasis.has(id)) continue;
    // Show where a small part goes on a large one, without shrinking the view to fit all of it.
    const box = posedBox(id, poses);
    if (!st.whole && !core.isEmpty() && extent(box) > 2 * Math.max(10, extent(core))) {
      if (!box.intersect(near).isEmpty()) frame(box);
    } else frame(box, posedCorners(id, poses));
  }
  // Follow installed mates to find the assembly this step works on. Older guides have no mates, so use contact.
  const touching = (a, b) => posedBox(a, poses).expandByScalar(5).intersectsBox(posedBox(b, poses));
  const connected = new Set(visible), rest = new Set([...shown].filter(id => !visible.has(id) && !benchIds.includes(id)));
  for (let size = -1; size !== connected.size;) {
    size = connected.size;
    for (const id of rest) {
      if (!(joints.length ? joints.some(m => m.part === id && connected.has(refId(m.to)) || refId(m.to) === id && connected.has(m.part))
        : [...connected].some(other => touching(id, other)))) continue;
      connected.add(id);
      rest.delete(id);
    }
  }
  // A part on its own says nothing about where it goes, so then let more of its neighbours in.
  const size = extent(framed), work = framed.clone().expandByScalar(joints.length ? 0 : 8);
  const alone = !((st.wires?.length || st.connect?.length) && emphasis.size > 1) && [...visible].every(id => emphasis.has(id));
  const added = new Map();
  if (!work.isEmpty()) for (const id of connected) {
    if (visible.has(id) || st.physics && st.highlight?.length) continue;
    if (modelFor(parts[id].spec)?.family === "usb_cable") {
      // Show a plug that is still in, so the picture tells the truth about power. Its length never sets the frame.
      if (joints.some(m => m.part === id && primary.has(refId(m.to)))) visible.add(id);
      continue;
    }
    const box = posedBox(id, poses), whole = extent(work.clone().union(box)) <= size * (alone ? 2 : 1.2);
    if (whole || box.intersectsBox(work)) { added.set(id, whole && box); visible.add(id); }
  }
  for (const [id, box] of added) {
    // Contact reached this part through one that is not in the picture. On its own it would float.
    if (!joints.length && ![...visible].some(other => other !== id && touching(id, other))) visible.delete(id);
    else if (box) frame(box, posedCorners(id, poses));
  }
  // Neighbouring screws and nuts hang in the air when the part they hold is left out, so leave them out too.
  const hardware = ["screw", "nut", "washer"];
  for (const id of added.keys()) if (hardware.includes(modelFor(parts[id].spec)?.family) &&
    joints.some(m => m.part === id && !visible.has(refId(m.to)) || refId(m.to) === id && !visible.has(m.part))) visible.delete(id);
  benchLayout(benchIds, visible, framed, poses);
  for (const id of benchIds) { visible.add(id); emphasis.add(id); points.push(...posedCorners(id, poses)); }
  // A cord hanging in space says nothing. Leave it out when what it is tied to is out of the picture.
  const tied = [...shown].filter(id => modelFor(parts[id].spec)?.family === "glasses");
  if (tied.length && !tied.some(id => visible.has(id))) for (const id of [...visible]) {
    if (!primary.has(id) && modelFor(parts[id].spec)?.family === "retention_cord") visible.delete(id);
  }
  return {visible, primary, emphasis, benchIds, points};
}
// Kit coordinates are screen pixels, with a dedicated row under each mesh for its caption.
let kit, kitPage = 0;
const kitPages = document.getElementById("kitpages");
kitPages.firstElementChild.onclick = () => { kitPage--; resize(true); };
kitPages.lastElementChild.onclick = () => { kitPage++; resize(true); };
function kitOrientation(spec, size) {
  const recipe = modelFor(spec);
  if (recipe?.kit_view?.rot) {
    return new THREE.Quaternion().setFromEuler(new THREE.Euler(...recipe.kit_view.rot.map(angle => angle * D2R)));
  }
  const axes = ["x", "y", "z"].sort((a, b) => size[a] - size[b]);
  const board = ["dev_board", "oled_panel"].includes(recipe?.family) || ["board", "phone"].includes(spec.shape);
  if (recipe?.family === "dev_board") {
    // Put the OLED's labeled edge at the top. Show the XIAO shield
    // upright with the USB-C opening facing the viewer.
    const tilt = new THREE.Euler(-.37, -.24, 0);
    return new THREE.Quaternion().setFromEuler(tilt)
      .multiply(new THREE.Quaternion().setFromEuler(new THREE.Euler(Math.PI/2,
        recipe.ports.usb_c ? -Math.PI/2 : Math.PI, 0)));
  }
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
    cableEnd(part.obj);
    if (part.obj.userData.bounds.isEmpty()) continue;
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
    const hint = key => items.map(({spec}) => spec[key]).find(v => typeof v === "string" && v.trim()) || "";
    const info = {what:hint("what"), recognise:hint("recognise"), tell_apart:hint("tell_apart")};
    entries.push({label, qty, poses, box, approximate, fits, info:info.what || info.recognise || info.tell_apart ? info : null});
  }
  return entries;
}
function layoutKit(w, h) {
  const inspecting = app.classList.contains("inspect"), inset = 15;
  const left = inspecting && w > 520 ? sidebar.offsetLeft + sidebar.offsetWidth + inset : inset;
  const right = w - inset, head = document.getElementById("head");
  const kitTools = document.getElementById("kittools");
  const closedTools = [...kitTools.querySelectorAll(":scope > details:not([hidden]) > summary")]
    .reduce((height, summary) => height + summary.offsetHeight + 14, 0);
  const headBottom = inspecting && w <= 520 ? sidebar.offsetTop + sidebar.offsetHeight
    : head.getBoundingClientRect().bottom - app.getBoundingClientRect().top;
  const top = Math.max(headBottom, kitTools.offsetTop + closedTools) + 5;
  const bottom = nav.offsetTop - 8;
  const width = right - left, height = Math.max(1, bottom - top);
  const quiet = document.body.classList.contains("quiet");
  // Measure the actual wrapped names at the host font size. Reserve room
  // for the tallest caption before scaling the meshes, even on later pages.
  const columns = Math.max(1, Math.min(kit.length, Math.floor(width / (quiet ? 85 : 136))));
  const cw = width / columns;
  hidePop(kitCard);
  labels.innerHTML = kit.map(({label, qty, info}, index) => info
    ? `<div class="kit-label info" data-kit="${index}" tabindex="0" role="button" aria-haspopup="dialog" aria-label="${escape(label)}: what it is" style="width:${cw-8}px"><b>${qty}×</b>${quiet ? "" : " <span>" + escape(label) + "</span>"}</div>`
    : `<div class="kit-label" title="${escape(label)}" style="width:${cw-8}px"><b>${qty}×</b>${quiet ? "" : " " + escape(label)}</div>`).join("");
  const captions = [...labels.children];
  const caption = Math.max(0, ...captions.map(el => el.offsetHeight));
  const rows = Math.ceil(kit.length / columns), rowMin = caption + 70;
  const paged = rows > 1 && rows * rowMin > height;
  const available = height - (paged ? 34 : 0);
  const perPage = columns * (paged ? Math.max(1, Math.floor(available / rowMin)) : rows);
  const pages = Math.ceil(kit.length / (perPage || 1));
  kitPage = Math.max(0, Math.min(kitPage, pages - 1));
  kitPages.hidden = !paged;
  kitPages.style.cssText = `top:${bottom-30}px;left:${left}px;width:${width}px`;
  kitPages.firstElementChild.disabled = kitPage === 0;
  kitPages.lastElementChild.disabled = kitPage + 1 >= pages;
  kitPages.querySelector("span").textContent = `${kitPage+1} / ${pages}`;
  const first = kitPage * perPage, count = Math.min(perPage, kit.length - first);
  const ch = available / Math.max(1, Math.ceil(count / columns));
  kit.forEach(({poses, box}, index) => {
    const i = index - first;
    const hidden = captions[index].hidden = i < 0 || i >= count;
    for (const {obj} of poses) obj.visible = !hidden;
    if (hidden) return;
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
    captions[index].style.left = `${x - cw / 2 + 4}px`;
    captions[index].style.top = `${y + heroH + 3}px`;
  });
  Object.assign(kitCamera, {right:w, bottom:-h});
  kitCamera.updateProjectionMatrix();
  labelsDirty = true;
}

// ---- voice: read each step aloud; listen for "next", "back", "repeat", "show text"
let voiceOn = false;
function stepWarnings(st) {
  const warnings = [];
  if (st.stop) warnings.push("Stop: " + st.stop);
  if (st.warning) warnings.push("Warning: " + st.warning);
  for (const item of [].concat(st.do || [])) {
    const line = (typeof item === "string" ? item : item.text).replace(/\*\*/g, "").trim();
    if (/^stop\b|^if\b.*\b(?:unplug|disconnect power|stop)\b/i.test(line)) warnings.push(line);
  }
  for (const check of st.checks || []) {
    if (check.stop) warnings.push("Stop: " + check.stop);
    if (check.warning) warnings.push("Warning: " + check.warning);
    if (typeof check.bad === "string") warnings.push("Warning: " + check.bad);
    if (check.bad === true && !check.warning && (check.text || check.expect)) {
      warnings.push("Warning: " + (check.text || check.expect));
    }
  }
  return warnings;
}
function showStepWarnings(st) {
  const alert = document.getElementById("step-warning");
  const warnings = stepWarnings(st);
  alert.textContent = warnings.join(" ");
  alert.hidden = !warnings.length;
}
function spoken(st) {
  const warnings = stepWarnings(st);
  if (st.say) return [...warnings, st.say].join(" ");
  const lines = [].concat(st.do || []).map(d => (typeof d === "string" ? d : d.text).replace(/\*\*/g, "").replace(/→/g, " to "));
  return [`${st.finish ? "" : `Step ${step + 1 - (SPEC.steps[0].kit ? 1 : 0)}. `}${st.title || ""}.`, ...warnings, ...lines].join(" ");
}
function speak() {
  if (!voiceOn || !("speechSynthesis" in window)) return;
  speechSynthesis.cancel(); const u = new SpeechSynthesisUtterance(spoken(SPEC.steps[step])); u.rate = 0.95; speechSynthesis.speak(u);
}

function go(i) {
  const fromKit = SPEC.steps[step]?.kit;
  const next = Math.max(0, Math.min(SPEC.steps.length - 1, i));
  if (step !== next) raysVisible = accessVisible = false;
  step = next;
  const st = SPEC.steps[step];
  showStepWarnings(st);
  hidePop(glossTip); hidePop(kitCard);
  pinnedFit = hoveredFit = null;
  bendVisible = false;
  app.classList.toggle("kit", !!st.kit);
  grid.visible = floor.visible = bench.visible = contacts.visible = !st.kit;
  gizmo.hidden = !!st.kit;
  controls.enabled = !st.kit;
  selectedPort = null; pinnedPort = false;
  const printOnly = printable.size > 0 && (!!couponFor(st) || !SPEC.steps.some(s => s.kit));
  const kitTools = document.getElementById("kittools");
  kitTools.hidden = !st.kit && !printOnly;
  kitTools.classList.toggle("print-only", printOnly);
  document.getElementById("kitparts").hidden = !st.kit;
  kitPages.hidden = true;
  if (st.kit) { goKit(st); return; }
  const history = SPEC.steps.slice(0, step + 1), shown = stepState(step), fresh = new Set(expand(st.add));
  const joints = history.flatMap(s => s.mates || []);
  const poses = Object.assign(Object.create(null), ...history.map(s => s.poses || {}));
  // A cable with both plugs in is drawn whole. With one plug in, only that end is drawn.
  const cableMates = new Map(), plugged = new Map();
  for (const st of history) {
    for (const id of expand(st.remove)) { cableMates.delete(id); plugged.delete(id); }
    for (const m of st.mates || []) for (const [id, port] of [[m.part, m.port], [refId(m.to), String(m.to).split(":")[1]]]) {
      const end = /^(end_[12])(_shoulder)?$/.exec(port)?.[1];
      if (!end) continue;
      plugged.set(id, new Set([...plugged.get(id) || [], end]));
      cableMates.set(id, plugged.get(id).size > 1 ? "both" : end);
    }
  }
  // A connected lead is drawn between its boards, so take the loose one off the bench.
  if (history.some(s => s.connect || s.leads)) for (const id of [...shown]) {
    if (parts[id].spec.end_state === "wired" || st._leads.some(w => w.cable === id)) shown.delete(id);
  }
  for (const [id, {obj}] of Object.entries(parts)) cableEnd(obj,
    st._visual.bench.includes(id) || !shown.has(id) ? "" : cableMates.get(id));
  const earlier = Object.assign(Object.create(null), ...history.slice(0, -1).map(s => s.poses || {}));
  const before = Object.create(null);
  if (step > 0) for (const id of stepState(step - 1)) before[id] = partPose(id, earlier);
  const stagedMoves = stageParts(st, poses);
  const picture = sceneParts(st, shown, poses, joints), {visible, primary, emphasis, benchIds} = picture;
  // The outline marks what the hands move. When nothing moves it marks the one part the step is about.
  if (st.finish) st.callouts = finishCallouts([...visible], poses);
  const moved = new Set([...expand(st.add), ...(st.mates || []).map(m => m.part), ...(st.stage || []).filter(s => !s.seated).map(s => s.part), ...benchIds]);
  const listed = st.highlight || [], about = new Set(listed.length < 5 ? expand(listed.slice(0, 1)) : []);   // five or more is the whole build
  const handled = id => emphasis.has(id) && (moved.size ? moved.has(id) : about.has(id));
  const compare = !st.finish && !st.connect && !st.physics && (!!st.wrong?.length || [...visible].some(id => !handled(id)));
  const now = performance.now();
  anim = [];
  for (const [id, part] of Object.entries(parts)) {
    const {obj} = part;
    const wasVisible = obj.visible && !fromKit;
    const {position:to, quaternion:qTo} = partPose(id, poses);
    const from = wasVisible ? obj.position.clone() : to.clone();
    const qFrom = wasVisible ? obj.quaternion.clone() : qTo.clone();
    const opacity = part.opacity = primary.has(id) ? 1 : st.fade ?? .94;
    const reveal = fresh.has(id) && !wasVisible && !benchIds.includes(id);
    obj.visible = visible.has(id) && !obj.userData.bounds.isEmpty();
    obj.scale.setScalar(1);
    part.accent = compare && handled(id);
    part.muted = emphasis.has(id) ? 0 : primary.has(id) || st._visual.context.includes(id) ? .55 : .85;
    part.seeThrough = 0;
    setFinish(part);
    if (reveal && go.started) from.add(new THREE.Vector3(...(st.explode || [0, 40, 0])));
    const flip = (st.flip || []).find(f => f.part === id);
    if (flip) qFrom.setFromEuler(new THREE.Euler(...flip.from.map(v => v * D2R)));
    const move = obj.visible && (reveal || flip || from.distanceToSquared(to) > 1e-10 || qFrom.angleTo(qTo) > 1e-6);
    obj.position.copy(to);
    obj.quaternion.copy(qTo);
    setOpacity(obj, reveal && go.started ? 0 : faded(opacity));
    if (move) anim.push({obj, part, from, to, qFrom, qTo, reveal:reveal && go.started, t0:now, dur:flip ? 1400 : 850});
  }
  clearExtras();
  st._forceLabels = [];
  // Everything below is measured on the finished pose. The animation starts after the view is chosen.
  scene.updateMatrixWorld(true);
  for (const w of st.wires || []) { const label = addWire(w); if (label) st._forceLabels.push(label); }
  const cuts = new Map();
  for (const lead of st._leads) {
    const cut = addLead(lead, visible);
    if (cut && primary.has(refId(cut.near)) && !cuts.has(refId(cut.to))) cuts.set(refId(cut.to), cut.at);
    if (lead.now && lead.label && !st.leads && ![...st.callouts || [], ...(st.insets || []).flatMap(i => i.callouts || [])].some(c => wireEnd(lead, c))) {
      st._forceLabels.push({at:lead.path[lead.path.length >> 1], text:lead.label});
    }
  }
  for (const id of visible) {
    const {obj} = parts[id], mesh = obj.userData.cableEnd && obj.userData.cableMeshes?.get(obj.userData.cableEnd)?.mesh;
    if (!mesh?.userData?.cut) continue;
    const at = obj.localToWorld(new THREE.Vector3(...mesh.userData.cut));
    breakMark(at, 1.5);
    cuts.set(id, at);
  }
  // Say where each cut wire goes. One label serves the whole bundle.
  const few = cuts.size <= 2 && (st.callouts || []).length + cuts.size <= 5;
  for (const [id, at] of cuts) {
    const usb = modelFor(parts[id].spec)?.family === "usb_cable";
    if (!few && !usb) continue;
    st._forceLabels.push({at:at.toArray(), text:`Goes on to ${usb ? st.power_from || "the computer" : shortName(id)}`, color:"quiet"});
  }
  for (const {start, dir, length} of stagedMoves) moveArrow(dir, start, length);
  addSpans(st);
  addMoves(st, picture, joints, before, stagedMoves);
  for (const a of st.arrows || []) {
    const dir = new THREE.Vector3(...(a.dir || [0, 1, 0])).normalize(), len = a.len || DEFAULT_ARROW_LENGTH;
    const ah = addExtra(directionArrow(dir, len, a.color || "#4795ff"));
    ah.userData.arrow = true;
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
    ghost.traverse(o => {
      if (!o.isMesh) return;
      o.castShadow = false;
      o.layers.set(0);
      o.material = mat("#cf222e", {opacity:.53, transparent:true, depthWrite:false});
      if (o.userData.decal) o.visible = false;
    });
    ghost.position.add(new THREE.Vector3(...(wgo.offset || [0, 0, 40])));
    ghost.rotation.set(...wgo.rotation.map(v => v*D2R));
    const label = {at:ghost.position.toArray(), text: "✗ " + (wgo.text || "not this way"), color: "red"};
    ghost.userData.ghost = {base:ghost.position.clone(), label};
    addExtra(ghost);
    st._forceLabels.push(label, {at:wgo.right_at || new THREE.Box3().setFromObject(src).getCenter(new THREE.Vector3()).toArray(), text: "✓ " + (wgo.right || "this way"), color: "green"});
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
  document.getElementById("stepno").textContent = st.finish ? "" : step + 1 - kitOffset;
  document.getElementById("stepname").textContent = st.title || "";
  // "do": the numbered how-to for this step. **bold** marks pad/part names; {#color} puts a wire-colour dot.
  const dol = document.getElementById("do"); dol.innerHTML = "";
  const glossed = new Set();      // each glossary term is marked at its first use in the step
  for (const item of [].concat(st.do || [])) {
    const li = document.createElement("li"), text = typeof item === "string" ? item : item.text;
    if (item.color) { const w = document.createElement("span"); w.className = "wire"; w.style.background = item.color; li.appendChild(w); }
    text.split(/(\*\*[^*]+\*\*)/).forEach(part => { if (!part) return;
      if (part.startsWith("**")) { const b = document.createElement("b"); appendGlossed(b, part.slice(2, -2), glossed); li.appendChild(b); }
      else appendGlossed(li, part.replace(/\*\*/g, ""), glossed); });
    dol.appendChild(li);
  }
  for (const id of expand(st.prints)) {
    const part = parts[id]?.spec;
    const supports = part && modelFor(part)?.orientation?.supports;
    if (!supports) continue;
    const li = document.createElement("li");
    li.textContent = `${part.label || id}. ${supports}`;
    dol.appendChild(li);
  }
  const teaching = teachBlocks(st);
  document.getElementById("teachbox").innerHTML = teaching.blocks.map(({name, text}) =>
    `<details class="teach"><summary>How to do this: ${escape(name)}</summary><div>${escape(text)}</div></details>`).join("");
  st._more = teaching.rest;
  const toolsBox = document.getElementById("toolsbox");
  if (!kitOffset && step === 0) fillTools(toolsBox); else toolsBox.hidden = true;   // no parts page: tools before step 1
  document.getElementById("kithint").hidden = true;
  const box = document.getElementById("partsbox"), counts = new Map();
  for (const id of st.finish ? expand(st.highlight) : fresh) { const p = parts[id].spec, key = p.label || p.id; const c = counts.get(key) || {n:0, p}; c.n += p.qty ?? 1; counts.set(key, c); }
  for (const b of st.bring||[]) counts.set(b.label, {n:b.qty||1, p:{color:b.color||"#8c959f", badges:b.badges}});
  for (const [k, c] of counts) if (!c.n) counts.delete(k);   // moved parts (qty 0) are not new parts to fetch
  box.innerHTML = [...counts].map(([k,{n,p}]) => `<div class="prow"><span class="sw" style="background:${safeColor(p.color)}"></span><span class="qty">${n}×</span><span>${escape(k)}</span></div>` + (p.badges?.length ? `<div class="badges">${p.badges.map(b=>`<span class="badge">${escape(b)}</span>`).join("")}</div>` : "")).join("");
  box.hidden = !!st.hideParts || !counts.size;
  document.getElementById("checks").innerHTML = (st.checks || []).filter(c => c.bad !== true && c.expect).map(c => `<div class="check${c.ask ? ' ask' : ''}">${icon(c.icon)}<span>${escape(c.expect)}</span>${c.ask ? '<span style="color:var(--ask)">?</span>' : c.test ? '<span class="try">Try it</span>' : SPEC.draft ? "" : '<span style="color:var(--ok)">✓</span>'}</div>`).join("");
  showMore(st);
  document.getElementById("instructions").scrollTop = 0;
  updateNavigation();
  insets = stepInsets(st, visible);
  viewFocus = stepFocus(st, picture);
  refreshInspection(st, false);
  resize(true, go.started);
  for (const a of anim) { a.obj.position.copy(a.from); a.obj.quaternion.copy(a.qFrom); }
  scene.updateMatrixWorld(true);
  for (const update of movingExtras) update();
  for (const o of extras) if (o.userData.settled) o.visible = !anim.length;   // wires appear once their boards arrive
  go.started = true;
  if (!EMBED) location.hash = "step-" + (step + 1);
  placeShadows(); speak();
}
// Name each part that can be seen on the finished build. Parts inside or behind another one stay in the list only.
function finishCallouts(ids, poses) {
  const boxes = ids.filter(id => !/screw|nut|washer|cable|wire/.test(modelFor(parts[id].spec)?.family || ""))
    .map(id => ({id, box:posedBox(id, poses)}));
  const seen = new Set(), out = [];
  for (const {id, box} of boxes) {
    const middle = box.getCenter(new THREE.Vector3()), name = shortName(id);
    if (seen.has(name) || (parts[id].spec.qty ?? 1) === 0 ||
      boxes.some(o => o.id !== id && extent(o.box) > extent(box) && (o.box.containsPoint(middle) ||
        o.box.max.z <= middle.z && box.min.z - o.box.max.z < 2 && o.box.max.y >= box.max.y - 1 && o.box.min.x < middle.x && o.box.max.x > middle.x))) continue;
    seen.add(name);
    const covered = boxes.some(o => o.id !== id && o.box.min.y > middle.y &&
      o.box.min.x < middle.x && o.box.max.x > middle.x && o.box.min.z < middle.z && o.box.max.z > middle.z);
    out.push({at:covered ? [middle.x, middle.y, box.min.z] : [middle.x, box.max.y, middle.z], text:name});
  }
  return out.slice(0, 8);
}
function goKit(st) {
  anim = []; clearExtras();
  insets = [];
  camT0 = 0;
  kit ||= buildKit();
  for (const part of Object.values(parts)) { part.obj.visible = false; part.accent = part.muted = 0; setFinish(part); setOpacity(part.obj, 1); }
  document.getElementById("kitlist").innerHTML = kit.map(g =>
    `<div class="prow"><span class="qty">${g.qty}×</span><span>${escape(g.label)}` +
    (g.approximate ? ' <span class="badge">approximate</span>' : "") + "</span></div>" +
    g.fits.map(recipe => '<details class="kitfits"><summary>' +
      escape(g.fits.length > 1 ? recipe.label + " print clearances" : "Print clearances") +
      '</summary><ul>' + recipe.fits.map(f =>
        `<li>${escape(f.feature)} for ${escape(f.mates_with)} · ${f.nominal_mm} → ${f.drawn_mm} mm (${escape(f.fit)})</li>`
      ).join("") + "</ul></details>").join("")).join("") + alsoNeeded();
  fillTools(document.getElementById("kitneeds"));
  fillShopping(document.getElementById("kitbuy"));
  fillReadback(document.getElementById("kitread"));
  document.getElementById("kithint").hidden = !kit.some(g => g.info) || document.body.classList.contains("quiet");
  st.say ||= "Here is everything you need. " + kit.map(g => `${g.qty} ${g.label}`).join(", ") + ".";
  document.getElementById("stepno").textContent = "";
  document.getElementById("stepname").textContent = st.title || "What you need";
  document.getElementById("do").innerHTML = ""; document.getElementById("partsbox").hidden = true;
  document.getElementById("teachbox").innerHTML = ""; document.getElementById("toolsbox").hidden = true;
  document.getElementById("checks").innerHTML = ""; showMore(st);
  updateNavigation();
  refreshInspection(st, false);
  resize(true);
  go.started = true;
  if (!EMBED) location.hash = "step-" + (step + 1);
  speak();
}
// ---- beginner material: glossary terms, how-to blocks, tools, part cards. Missing fields show nothing.
const GLOSSARY = SPEC.glossary && typeof SPEC.glossary === "object" && !Array.isArray(SPEC.glossary) ? SPEC.glossary : {};
const glossKeys = new Map(Object.entries(GLOSSARY).filter(([k, v]) => k && typeof v === "string").map(([k, v]) => [k.toLowerCase(), [k, v]]));
const glossPattern = glossKeys.size ? new RegExp(`(?<![A-Za-z0-9])(${[...glossKeys.keys()].sort((a, b) => b.length - a.length)
  .map(k => k.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})(?:s|es)?(?![A-Za-z0-9])`, "gi") : null;   // plurals: "pin strips", "bridges"
// Everyday senses that are not the glossary term ("short ends" is not a short circuit).
const GLOSS_SKIP = {short:/^\s+(?:ends?|side|screws?|wires?|bar|length|piece|pins?|strip)\b/i};
function appendGlossed(parent, text, seen) {
  if (!glossPattern) { parent.append(text); return; }
  let last = 0;
  for (const m of text.matchAll(glossPattern)) {
    const key = m[1].toLowerCase();
    if (seen.has(key) || GLOSS_SKIP[key]?.test(text.slice(m.index + m[0].length))) continue;
    seen.add(key);
    parent.append(text.slice(last, m.index));
    const term = document.createElement("span");
    term.className = "gloss"; term.tabIndex = 0; term.dataset.term = key; term.textContent = m[0];
    term.setAttribute("aria-describedby", "glosstip");
    parent.append(term);
    last = m.index + m[0].length;
  }
  parent.append(text.slice(last));
}
const SKILL_NAMES = {soldering:"Soldering", printing:"Printing a part", firmware:"Uploading code", calipers:"Using calipers",
  multimeter:"Using a multimeter"};
const SKILL_WORDS = {soldering:/solder/i, printing:/print|slicer/i, firmware:/upload|arduino|firmware|code/i, calipers:/caliper/i,
  multimeter:/multimeter|\bmeter\b/i};
// A `teach` skill shows its "How to…" paragraph from `more` (or its lesson link) as an expandable block.
function teachBlocks(st) {
  const skills = [...new Set([...(Array.isArray(st.teach) ? st.teach : st.teach ? [st.teach] : []),
    ...(Array.isArray(st.lessons) ? st.lessons.map(l => l?.skill) : [])].filter(x => typeof x === "string"))];
  const paragraphs = typeof st.more === "string" ? st.more.split(/\n\s*\n/) : [];
  const howTo = paragraphs.filter(p => /^\s*(?:how to\b|uploading\b)|\(first time\)|for the first time/i.test(p));
  const used = new Set(), blocks = [];
  for (const skill of skills) {
    const text = howTo.find(p => !used.has(p) && (SKILL_WORDS[skill]?.test(p.slice(0, 60)))) ||
      howTo.find(p => !used.has(p) && SKILL_WORDS[skill]?.test(p)) || (skills.length === 1 ? howTo.find(p => !used.has(p)) : null);
    const lesson = (Array.isArray(st.lessons) ? st.lessons : []).find(l => l?.skill === skill && l.ref);
    if (!text && !lesson) continue;
    if (text) used.add(text);
    blocks.push({name:SKILL_NAMES[skill] || words(skill), text:(text || "") + (lesson ? `${text ? "\n\n" : ""}Lesson ${lesson.ref}` : "")});
  }
  const rest = paragraphs.filter(p => !used.has(p)).join("\n\n");
  return {blocks, rest:used.size ? rest : st.more};
}
const toolLabel = t => typeof t === "string" ? t : t && typeof t === "object" ? (t.label || t.id || "") : "";
function fillTools(box) {
  const tools = (Array.isArray(SPEC.tools) ? SPEC.tools : []).map(toolLabel).filter(Boolean);
  box.hidden = !tools.length;
  if (!tools.length) return;
  box.querySelector("summary").textContent = `Tools you need (${tools.length})`;
  box.querySelector("ul").innerHTML = tools.map(t => `<li>${escape(t)}</li>`).join("");
}
// What the user owns, has in the cart and still needs, once the project has a buy list.
function fillShopping(box) {
  const shop = SPEC.shopping;
  box.hidden = !shop?.rows?.length;
  if (box.hidden) return;
  const sum = key => shop.rows.reduce((total, row) => total + (row[key] || 0), 0);
  const unknown = shop.rows.filter(row => row.to_buy == null).length;
  box.querySelector("summary").textContent = `Shopping: ${sum("owned")} owned, ${sum("in_cart")} in cart ` +
    `(RM ${Number(shop.total_rm || 0).toFixed(2)}), ${sum("to_buy") + unknown} to buy`;
  document.getElementById("buylist").innerHTML = shop.rows.map(row => {
    const state = row.to_buy == null ? "Choose a part" : [row.owned && `${row.owned} owned`, row.in_cart && `${row.in_cart} in cart`,
      row.to_buy && `${row.to_buy} to buy`].filter(Boolean).join(", ");
    return `<div class="buyrow"><span>${escape(row.label)}</span><b>${escape(state)}</b></div>`;
  }).join("") + (shop.cart_status === "FAIL" ? '<p class="buynote">The cart does not match the list yet.</p>' : "") +
    (shop.note ? `<p class="buynote">${escape(shop.note)}</p>` : "") + '<p class="buynote">Shipping is not included.</p>';
}
// The box measured against the design brief (check_build/readback), and whether anything changed since.
function fillReadback(box) {
  const rb = SPEC.readback;
  box.hidden = !rb?.rows?.length;
  if (box.hidden) return;
  const count = s => rb.rows.filter(r => r.status === s).length;
  box.classList.toggle("stale", !!rb.stale);
  box.classList.toggle("fail", !rb.stale && rb.status !== "PASS");
  const what = rb.target === "casing" ? "Casing check" : "Box check";
  box.querySelector("summary").textContent = (rb.stale ? `${what}: out of date` :
    `${what}: ${rb.status === "PASS" ? "passed" : "failed"}`) + ` (${count("PASS")} pass, ${count("FAIL")} fail)`;
  document.getElementById("readlist").innerHTML =
    (rb.stale ? `<p class="buynote readstale">${escape((rb.why || []).join(" "))} Check it again before you print.</p>` : "") +
    rb.rows.map(r => `<div class="readrow"><span class="gate-${escape(r.status)}">${r.status === "PASS" ? "✓" : "✗"}</span> ` +
      `${escape(r.what)}<b>${escape(r.text)}</b></div>`).join("") +
    (rb.not_measured?.length ? `<p class="buynote">Not measured (${rb.not_measured.length}): ${escape(rb.not_measured.join("; "))}</p>` : "") +
    '<p class="buynote">Read from the drawn file, not a print.</p>';
}
// BOM lines with no part on the parts page (cord, pads, jumpers): listed under the parts with their hints.
function alsoNeeded() {
  const ids = new Set(Object.keys(parts));
  const rows = (Array.isArray(SPEC.bom) ? SPEC.bom : []).filter(b => b && typeof b === "object" && !ids.has(b.id) && (b.qty ?? 1) > 0 && b.part);
  if (!rows.length) return "";
  return '<div class="also">Also in the box</div>' + rows.map(b => `<div class="prow"><span class="qty">${escape(b.qty ?? 1)}×</span><span>${escape(b.part)}</span></div>` +
    (b.what || b.recognise ? `<div class="what">${escape([b.what, b.recognise].filter(Boolean).join(" "))}</div>` : "")).join("");
}
const glossTip = document.getElementById("glosstip"), kitCard = document.getElementById("kitcard");
let pinnedPop = null;
function hidePop(pop) { pop.hidden = true; if (pinnedPop?.pop === pop) pinnedPop = null; }
function placePop(pop, anchor, prefer = "below") {
  pop.hidden = false;
  const a = anchor.getBoundingClientRect(), box = app.getBoundingClientRect(), w = pop.offsetWidth, h = pop.offsetHeight;
  const left = clamp(a.left - box.left + a.width / 2 - w / 2, 8, Math.max(8, box.width - w - 8));
  const below = a.bottom - box.top + 6, above = a.top - box.top - h - 6;
  const top = prefer === "above" ? (above >= 8 ? above : below) : (below + h <= box.height - 8 ? below : Math.max(8, above));
  pop.style.left = `${left}px`; pop.style.top = `${top}px`;
}
function showGloss(term) {
  const entry = glossKeys.get(term.dataset.term);
  if (!entry) return;
  glossTip.innerHTML = `<b>${escape(entry[0])}</b>: ${escape(entry[1])}`;
  placePop(glossTip, term);
}
function showKitCard(caption) {
  const g = kit?.[Number(caption.dataset.kit)];
  if (!g?.info) return;
  const {what, recognise, tell_apart} = g.info;
  kitCard.innerHTML = `<b>${escape(g.qty)}× ${escape(g.label)}</b>` + (what ? `<p>${escape(what)}</p>` : "") +
    (recognise ? `<p><span class="k">How to spot it:</span> ${escape(recognise)}</p>` : "") +
    (tell_apart ? `<p><span class="k">Don't mix it up:</span> ${escape(tell_apart)}</p>` : "");
  placePop(kitCard, caption, "above");
}
function popFor(el) { return el.classList.contains("gloss") ? [glossTip, showGloss] : [kitCard, showKitCard]; }
const popTarget = e => e.target.closest?.(".gloss, .kit-label.info");
app.addEventListener("pointerover", e => {
  const el = popTarget(e); if (!el || e.pointerType === "touch" || pinnedPop) return;
  const [, show] = popFor(el); show(el);
});
app.addEventListener("pointerout", e => {
  const el = popTarget(e); if (!el || pinnedPop?.el === el) return;
  const [pop] = popFor(el); if (!pinnedPop || pinnedPop.pop !== pop) pop.hidden = true;
});
app.addEventListener("click", e => {
  const el = popTarget(e);
  if (!el) { if (pinnedPop && !pinnedPop.pop.contains(e.target)) hidePop(pinnedPop.pop); return; }
  const [pop, show] = popFor(el);
  if (pinnedPop?.el === el) { hidePop(pop); return; }
  for (const other of [glossTip, kitCard]) other.hidden = true;
  show(el); pinnedPop = {el, pop};
});
app.addEventListener("focusin", e => { const el = popTarget(e); if (el) popFor(el)[1](el); });
app.addEventListener("focusout", e => { const el = popTarget(e); if (el && pinnedPop?.el !== el) popFor(el)[0].hidden = true; });
app.addEventListener("keydown", e => {
  const el = popTarget(e);
  if (el && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); el.click(); }
  if (e.key === "Escape") { hidePop(glossTip); hidePop(kitCard); closeGlossary(); }
});
const glossBtn = document.getElementById("glossbtn"), glossPanel = document.getElementById("glossarypanel");
function closeGlossary() { glossPanel.hidden = true; glossBtn.setAttribute("aria-expanded", "false"); }
if (glossKeys.size) {
  glossBtn.hidden = false;
  glossPanel.querySelector("dl").innerHTML = [...glossKeys.values()].sort((a, b) => a[0].localeCompare(b[0]))
    .map(([k, v]) => `<dt>${escape(k)}</dt><dd>${escape(v)}</dd>`).join("");
  glossBtn.onclick = () => { const open = glossPanel.hidden; glossPanel.hidden = !open; glossBtn.setAttribute("aria-expanded", String(open)); };
  document.getElementById("glossclose").onclick = closeGlossary;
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
  const structural = structuralChecks(st), calculations = structuralRecords(st);
  const moreText = st._more ?? st.more;
  if (moreText && !structural.length && !calculations.length) views.push(["Details", () => { body.textContent = moreText; }]);
  if (structural.length || calculations.length) views.push(["Maths", () => {
    body.innerHTML = `<div class="math">${calculations.length ? calculations.map(structuralCard).join("") :
      structural.map(c => `<p>${escape(c)}</p>`).join("")}</div>`;
    if (moreText) body.append(document.createTextNode(moreText));
    if (beamCases(st).length) {
      const button = document.createElement("button");
      button.className = "inspection-launch";
      button.textContent = `Show bending (${BEND_SCALE}×)`;
      button.setAttribute("aria-pressed", bendVisible);
      button.onclick = () => {
        bendVisible = !bendVisible;
        button.setAttribute("aria-pressed", bendVisible);
        drawInspection(st);
        resize(true, true);
      };
      body.prepend(button);
    }
  }]);
  tabs.innerHTML = "";
  views.forEach(([name, fill], k) => { const b = document.createElement("button"); b.textContent = name;
    b.onclick = e => { e.preventDefault(); [...tabs.children].forEach(x => x.classList.remove("on")); b.classList.add("on"); fill(); };
    tabs.appendChild(b); if (k === 0) { b.classList.add("on"); fill(); } });
  tabs.style.display = views.length > 1 ? "" : "none";
  document.getElementById("moresum").textContent = w.plain ? "Why?" : "Read more";
  more.style.display = views.length ? "" : "none"; more.open = false;
}

const {fits:fitRows = [], screw_engagement:screwRows = [], optics, geometry:findings = [],
  measurements_needed:measurements = [], warnings = [], review_checks:reviewChecks = [],
  bom_gates:bomGates = [], physics:physicsRecords = []} = SPEC.checks || {};
const inspection = document.getElementById("inspection"), auditBtn = document.getElementById("auditbtn");
const inspectionTabs = document.getElementById("inspection-tabs"), inspectionBody = document.getElementById("inspection-body");
const inspectionLinks = document.getElementById("inspection-links");
const inspectionTitle = document.getElementById("inspection-title");
const mm = (value, unit="mm") => value == null ? "—" : Array.isArray(value)
  ? `${value.map(v => mm(v, "")).join(" to ")}${unit ? ` ${unit}` : ""}`
  : `${Number.isFinite(value) ? Number(value.toPrecision(5)) : value}${unit ? ` ${unit}` : ""}`;
const words = name => String(name ?? "").replaceAll("_", " ");
const partName = id => parts[id]?.spec.label || id;
const evidence = label => label ? `<span class="evidence">${escape(label)}</span>` : "";
const verdict = status => status ? `<b class="gate-${escape(status)}">${escape(status)}</b>` : "";
const datum = (name, value, unit) => value == null ? "" : `<dt>${escape(name)}</dt><dd>${escape(mm(value, unit))}</dd>`;
const missing = names => names?.length ? `<p>Needed: ${names.map(escape).join(", ")}</p>` : "";
const structuralPattern = /\b(?:bend(?:ing)?|strength margin|pull margin|shear margin|deflection)\b/i;
const structuralChecks = st => (st.checks || []).filter(c => c.icon === "calc" && structuralPattern.test(c.expect || "")).map(c => c.expect);

function renderSource(source) {
  if (source == null) return "Source unavailable";
  if (typeof source !== "object") return escape(source);
  return Object.entries(source).map(([key, value]) => `${Array.isArray(source) ? "" : `${escape(words(key))}: `}${renderSource(value)}`).join(" · ");
}
function quantityText(input) {
  const unit = input.unit ?? "";
  if (input.min != null && input.max != null && input.min !== input.max) return mm([input.min, input.max], unit);
  return mm(input.nominal ?? input.min ?? input.value, unit);
}
function inputRows(inputs = []) {
  if (!inputs.length) return "";
  if (inputs[0].dimension) return inputs.map(input => `<h4>${escape(words(input.dimension))}</h4>${inputRows(input.inputs)}`).join("");
  return `<table class="math-inputs"><caption>Inputs and sources</caption><thead><tr><th scope="col">Input</th><th scope="col">Value and evidence</th></tr></thead><tbody>${inputs.map(input => {
    const {name, label, source, model, nominal, minus, plus, coefficient, unit = "mm"} = input;
    let value = quantityText(input);
    if (nominal != null && minus != null && plus != null) value = `${n(nominal)} ${minus === plus ? `± ${n(plus)}` :
      `−${n(minus)} / +${n(plus)}`} ${unit}`;
    if (value && coefficient != null && coefficient !== 1) value += ` × ${coefficient}`;
    const limits = [["Clearance floor", input.gap_min], ["CAD floor", input.CAD_floor], ["Minimum CAD size", input.draw_min], ["Play limit", input.play_limit],
      ["Minimum interference", input.min_interference_mm], ["Maximum interference", input.max_interference_mm]];
    const printer = model ? `<dl>${datum("Scale", model.scale, "")}${datum("Offset", model.offset_mm)}${datum("Lower error", model.minus_mm)}${datum("Upper error", model.plus_mm)}${datum("Scale drift per mm", model.drift_per_mm, "")}${datum("Calibrated range", model.range_mm)}</dl>${evidence(model.label)} ${JSON.stringify(source) === JSON.stringify(model.source) ? "" : renderSource(model.source)}` : "";
    return `<tr><th scope="row">${escape(words(name || input.reference || "Input"))}</th><td>${value === "—" ? "" : `${escape(value)} `}${evidence(label)}<div>${renderSource(source)}</div>${printer}${limits.some(([, v]) => v != null) ? `<dl>${limits.map(([k, v]) => datum(k, v)).join("")}</dl>` : ""}</td></tr>`;
  }).join("")}</tbody></table>`;
}
const n = value => mm(value, "");
function mathsSteps(steps, label) {
  if (!steps.length) return "";
  return `<ol class="math-steps">${steps.map(([name, formula, numbers, value, unit, resultLabel]) => `<li><strong>${escape(name)}</strong>
    <div>${escape(formula)}</div>${numbers ? `<div>${escape(numbers)}</div>` : ""}
    ${value == null ? "" : `<div><b>${escape(mm(value, unit))}</b> ${evidence(resultLabel || label)}</div>`}</li>`).join("")}</ol>`;
}
function maths(steps, inputs, details = "") {
  return steps || inputs?.length || details ? `<details class="math"><summary>Show the maths</summary>${steps}${inputRows(inputs)}${details}</details>` : "";
}
function fitDimensions(fit) {
  const fields = ["clearance_min", "clearance_max", "floor", "play_limit", "drawn_mm", "feature_nominal"];
  const axes = [...new Set(fields.flatMap(key => Object.keys(fit[key] ?? {})))];
  return (axes.length ? axes : [""]).map(name => ({name, ...Object.fromEntries(fields.map(key =>
    [key, typeof fit[key] === "object" && fit[key] !== null ? fit[key][name] : fit[key]]))}));
}
function clearanceBar({name, clearance_min:min, clearance_max:max, floor, play_limit:play}, status) {
  const axis = name ? `<p><b>${escape(words(name))}</b></p>` : "";
  const legend = [`${mm(min, "")} to ${mm(max)}`, "0 mm", floor == null ? "" : `Floor ${mm(floor)}`,
    `Play limit ${play == null ? "needed" : mm(play)}`].filter(Boolean);
  const marks = [[0, "currentColor", "", "1", "Zero 0 mm"], [floor, "var(--ask)", "2 2", "2", `Floor ${mm(floor)}`],
    [play, "var(--accent)", "4 2", "3", `Play limit ${mm(play)}`]].filter(([v]) => Number.isFinite(v));
  const limitText = `<p class="fit-ticks">${marks.map(([, , , key, title]) => `<span><b>${key}</b> ${escape(title)}</span>`).join("")}${play == null ? "<span>Play limit needed</span>" : ""}</p>`;
  if (!Number.isFinite(min) || !Number.isFinite(max)) return `${axis}<p>Clearance unknown</p>${limitText}`;
  const values = [0, min, max, floor, play].filter(Number.isFinite);
  const left = Math.min(...values), span = Math.max(...values) - left || 1;
  const x = value => 9 + 262 * (value - left) / span;
  let lastLabel = -20;
  const ticks = marks.sort(([a], [b]) => a - b).map(([v, color, dash, key], i) => {
    const at = x(v), ceiling = 272 - 14 * (marks.length - i - 1);
    const labelAt = Math.min(ceiling, Math.max(at, lastLabel + 14));
    lastLabel = labelAt;
    return `<path d="M ${at} 5 V 20 L ${labelAt} 26" fill="none" stroke="${color}" stroke-width="1.5" stroke-dasharray="${dash}"/><text x="${labelAt}" y="39" text-anchor="middle" fill="${color}">${key}</text>`;
  }).join("");
  return `${axis}<svg class="fit-scale" viewBox="0 0 280 47" preserveAspectRatio="none" role="img" aria-label="${escape(legend.join(", "))}">
    <path d="M 3 13 H 277" stroke="var(--line)" stroke-width="2"/>
    ${ticks}<path d="M ${x(min)} 9 V 17 M ${x(min)} 13 H ${x(max)} M ${x(max)} 9 V 17" fill="none" stroke="${status === "FAIL" ? "var(--bad)" : status === "PASS" ? "var(--ok)" : "var(--ask)"}" stroke-width="3"/>
    </svg><p><b>${escape(legend[0])}</b> clearance</p>${limitText}`;
}
function fitMath(fit) {
  const steps = fitDimensions(fit).map(d => {
    const inputs = d.name ? fit.inputs.find(input => input.dimension === d.name)?.inputs : fit.inputs;
    const model = inputs?.find(input => input.model)?.model;
    const limits = inputs?.find(input => input.gap_min != null);
    const mating = fit.mating_bounds?.[d.name || "size"] || {min:fit.mating_min, max:fit.mating_max, nominal:fit.mating_nominal};
    const draw = d.drawn_mm ?? d.feature_nominal;
    if (!model || !limits || !Number.isFinite(draw) || mating.min == null || d.clearance_min == null) return "";
    const {scale, drift_per_mm:drift = 0, offset_mm:offset, minus_mm:minus, plus_mm:plus} = model;
    const prototype = model.unbiased_prototype ? Math.max(.5, .005 * draw) : null;
    const lower = (scale - drift) * draw + offset - minus;
    const upper = (scale + drift) * draw + offset + plus;
    const low = prototype == null ? lower : Math.min(lower, draw - prototype);
    const high = prototype == null ? upper : Math.max(upper, draw + prototype);
    const required = mating.max + limits.gap_min;
    const biased = (required - offset + minus) / (scale - drift);
    const needed = prototype == null ? biased : Math.max(biased, required + .5, required / .995);
    const minima = [needed, limits.CAD_floor == null ? null : mating.nominal + limits.CAD_floor, limits.draw_min].filter(v => v != null);
    return `${d.name ? `<h4>${escape(words(d.name))}</h4>` : ""}${mathsSteps([
      ["Choose a size to draw", "Use the largest of the calculated minimum and any CAD size limits",
        `Max(${minima.map(n).join(", ")})`, d.feature_nominal, "mm"],
      ["Smallest printed opening", prototype == null ? "Lower end of the fitted printer interval" : "Lower of the fitted interval and the prototype limit",
        prototype == null ? n(lower) : `min(${n(lower)}, ${n(draw - prototype)})`, low, "mm"],
      ["Largest printed opening", prototype == null ? "Upper end of the fitted printer interval" : "Upper of the fitted interval and the prototype limit",
        prototype == null ? n(upper) : `max(${n(upper)}, ${n(draw + prototype)})`, high, "mm"],
      ["Clearance in the tightest case", "Smallest opening − largest mating part", `${n(low)} − ${n(mating.max)}`, d.clearance_min, "mm"],
      ["Clearance in the loosest case", "Largest opening − smallest mating part", `${n(high)} − ${n(mating.min)}`, d.clearance_max, "mm"],
    ], fit.label)}`;
  }).join("");
  return maths(steps, fit.inputs, missing(fit.missing));
}
function screwCard(screw) {
  const margins = [["Reach margin, worst", screw.margin_min_mm], ["Reach margin, best", screw.margin_max_mm],
    ["Full-thread start margin", screw.thread_start_margin_mm], ["Full-thread end margin", screw.thread_end_margin_mm], ["Tip clearance", screw.tip_clearance_mm]];
  const b = screw.bounds || {};
  const steps = mathsSteps([
    ["Shortest screw reaches the far face", "Shortest screw − thickest stack − thickest nut", [b.screw?.[0], b.stack?.[1], b.nut?.[1]], screw.margin_min_mm],
    ["Longest screw protrudes beyond the far face", "Longest screw − thinnest stack − thinnest nut", [b.screw?.[1], b.stack?.[0], b.nut?.[0]], screw.margin_max_mm],
    ["Full threads start before the nut", "Thinnest stack − latest first full thread", [b.stack?.[0], b.thread_start?.[1]], screw.thread_start_margin_mm],
    ["Full threads reach through the nut", "Earliest last full thread − thickest stack − thickest nut", [b.thread_end?.[0], b.stack?.[1], b.nut?.[1]], screw.thread_end_margin_mm],
    ["Room left for the tip", "Allowed protrusion − longest protrusion", [b.max_tip_mm, screw.margin_max_mm], screw.tip_clearance_mm],
  ].filter(([, , , value]) => value != null).map(([name, formula, values, value]) =>
    [name, formula, values.every(Number.isFinite) ? values.map(n).join(" − ") : "", value, "mm"]), screw.label);
  return `<article class="audit-row"><div class="audit-title">${escape(partName(screw.part))} ${verdict(screw.verdict)} ${evidence(screw.label)}</div>
    ${screw.error ? `<p>${escape(screw.error)}</p>` : ""}${margins.some(([, v]) => v != null) ? `<dl class="math">${margins.map(([k, v]) => datum(k, v)).join("")}</dl>` : ""}${maths(steps, screw.inputs, missing(screw.missing))}</article>`;
}

function structuralRecords(st) {
  const number = SPEC.steps.indexOf(st) + 1 - kitOffset;
  return physicsRecords.filter(row => row.anchors?.step != null ? row.anchors.step === number :
    structuralChecks(st).length && ["cantilever", "fastener_joint", "simply_supported_beam"].includes(row.check));
}

function structuralMath(row) {
  const q = Object.fromEntries(row.inputs.map(input => [input.name, input]));
  const r = row.result;
  const shown = value => value ? `(${quantityText(value)})` : "—";
  const F = shown(q.force), L = shown(q.length), E = shown(q.youngs_modulus), I = shown(r.second_moment_of_area);
  const width = shown(q["section.width"]), height = shown(q["section.height"]);
  const outer = shown(q["section.outer"] || q["section.diameter"]), inner = shown(q["section.inner"]);
  const c = q["section.c"] ? shown(q["section.c"]) : `${q["section.width"] ? height : outer} ÷ 2`;
  const inertia = {rect:`${width} × ${height}³ ÷ 12`, round:`π × ${outer}⁴ ÷ 64`,
    tube:`π × (${outer}⁴ − ${inner}⁴) ÷ 64`, given:shown(q["section.I"])}[q["section.type"]?.value];
  const defs = row.check === "cantilever" ? [
    ["Bending moment at the support", "bending_moment", `${F} × ${L}`],
    ["Section’s resistance to bending", "second_moment_of_area", inertia],
    ["Peak bending stress", "max_bending_stress", `${shown(r.bending_moment)} × (${c}) ÷ ${I}`],
    ["Movement at the free end", "tip_deflection", `${F} × ${L}³ ÷ (3 × ${E} × ${I})`],
    ["Strength divided by bending stress", "safety_factor", `${shown(q.strength)} ÷ ${shown(r.max_bending_stress)}`],
  ] : row.check === "fastener_joint" ? [
    ...(q.tension ? [["Pull on each fastener", "tension_per_fastener", `${shown(q.tension)} ÷ ${shown(q.count)}`],
      ["Safety factor against pull", "tension_safety_factor", `${shown(q.stress_area)} × ${shown(q.proof_strength)} ÷ ${shown(r.tension_per_fastener)}`]] : []),
    ...(q.shear ? [["Shear across each fastener", "shear_per_fastener", `${shown(q.shear)} ÷ (${shown(q.count)} × ${q.shear_planes?.value ?? 1})`],
      ["Safety factor against shear", "shear_safety_factor", `${shown(q.stress_area)} × ${shown(q.shear_strength)} ÷ ${shown(r.shear_per_fastener)}`]] : []),
  ] : [];
  if (defs.length) return mathsSteps(defs.map(([name, key, numbers], i) => {
    const result = r[key];
    return [name, row.formulas[i], numbers, result?.value, result?.unit, result?.label];
  }), row.label);
  if (row.check === "simply_supported_beam") {
    const span = shown(q.span), position = q.position ? shown(q.position) : `${span} ÷ 2`;
    const b = `${span} − (${position})`, P = shown(q.point_load), w = shown(q.udl);
    const pointMoment = `${P} × (${position}) × (${b}) ÷ ${span}`;
    const pointBend = `${P} × near support distance × (span² − near support distance²)¹·⁵ ÷ (9√3 × ${E} × ${I} × ${span})`;
    const combine = (point, uniform) => [q.point_load && point, q.udl && uniform].filter(Boolean).join(" + ");
    const steps = [
      ["Section’s resistance to bending", row.formulas.at(-3), inertia, r.second_moment_of_area],
      ["Largest bending moment", "Add the moments from the point and distributed loads",
        combine(pointMoment, `${w} × ${span}² ÷ 8`), r.max_moment],
      ["Greatest bending deflection", "Add the deflections from both load types",
        combine(pointBend, `5 × ${w} × ${span}⁴ ÷ (384 × ${E} × ${I})`), r.max_deflection],
      ["Peak bending stress", row.formulas.at(-2), `${shown(r.max_moment)} × (${c}) ÷ ${I}`, r.max_stress],
      ["Strength divided by bending stress", row.formulas.at(-1), `${shown(q.strength)} ÷ ${shown(r.max_stress)}`, r.safety_factor],
    ];
    return mathsSteps(steps.map(([name, formula, numbers, result]) => [name, formula, numbers, result.value, result.unit, result.label]));
  }
  const results = row.check === "planar_equilibrium" ? r.reactions.map(item => [`${item.support} · ${item.reaction}`, item]) :
    Object.entries(r).filter(([, value]) => value && typeof value === "object" && "value" in value);
  const balance = ["Horizontal forces balance", "Vertical forces balance", "Moments about the origin balance"];
  return mathsSteps(row.formulas.map((formula, i) => [row.check === "planar_equilibrium" ? balance[i] : `Calculation ${i + 1}`, formula]), row.label) +
    `<dl>${results.map(([key, value]) => `<dt>${escape(words(key))}</dt><dd>${escape(quantityText(value))} ${evidence(value.label)}</dd>`).join("")}</dl>`;
}

function structuralCard(row) {
  const title = {cantilever:"Cantilever bending", fastener_joint:"Fastener joint", simply_supported_beam:"Two-support beam"};
  return `<article class="audit-row"><div class="audit-title">${escape(title[row.check] || words(row.check))}${row.part ? ` · ${escape(partName(row.part))}` : ""}
    ${verdict(row.pass === true ? "PASS" : row.pass === false ? "FAIL" : "UNKNOWN")} ${evidence(row.label)}</div>
    ${maths(structuralMath(row), row.inputs)}</article>`;
}

let inspectionView = "", pinnedFit = null, hoveredFit = null;
let raysVisible = false, accessVisible = false, bendVisible = false;
const BEND_SCALE = 6;
const findingNames = {collision:"Collision", clearance_low:"Clearance too small", insertion_blocked:"Insertion blocked",
  access_blocked:"Access blocked", sight_blocked:"Sight blocked"};
const viewNames = {summary:"Checks", fits:"Fits", optics:"Optics", geometry:"Geometry", screws:"Fasteners", physics:"Physics", coupon:"Coupon"};

function stepEvidence(st) {
  const added = expand(st.add), number = step + 1 - kitOffset;
  const coupon = couponFor(st);
  const geometry = findings.filter(f => !st.kit && (f.step === number || f.step == null && step === SPEC.steps.length - 1));
  const zones = (SPEC.access || []).filter(zone => !st.kit && (findings.some(f => geometry.includes(f) && f.zone === zone.name) ||
    step === SPEC.steps.length - 1 || zone.steps?.includes(number)));
  const activeFits = fitRows.filter(f => f.parts?.some(id => added.includes(id)) || fitMates(f, st.mates || []).some(m =>
    added.includes(m.part) || added.includes(m.to.split(":")[0])));
  return {fits:activeFits, geometry, zones, coupon,
    screws:screwRows.filter(s => added.includes(s.part)), paths:insertionPaths(st)};
}
function closeInspection(restoreFocus = false) {
  inspectionView = "";
  pinnedFit = hoveredFit = null;
  refreshInspection(SPEC.steps[step]);
  if (restoreFocus) auditBtn.focus();
}
function openInspection(view, focus = true) {
  inspectionView = view;
  pinnedFit = hoveredFit = null;
  refreshInspection(SPEC.steps[step]);
  if (focus) inspectionTabs.querySelector('[aria-pressed="true"]')?.focus();
}
function refreshInspection(st, reframe = true) {
  const data = stepEvidence(st);
  app.classList.toggle("coupon", !!data.coupon);
  const haveSummary = reviewChecks.length || measurements.length || warnings.length;
  const tabs = [haveSummary && "summary", data.fits.length && "fits", optics && !st.kit && "optics",
    (data.geometry.length || data.zones.length || data.paths.length) && "geometry", data.screws.length && "screws",
    physicsRecords.length && "physics", data.coupon && "coupon"].filter(Boolean);
  if (inspectionView && !tabs.includes(inspectionView)) inspectionView = tabs[0] || "";
  inspection.hidden = !inspectionView;
  app.classList.toggle("inspect", !!inspectionView);
  auditBtn.hidden = !tabs.length;
  auditBtn.setAttribute("aria-expanded", !!inspectionView);
  auditBtn.classList.toggle("on", !!inspectionView);
  inspectionLinks.replaceChildren();
  for (const [view, label] of [["fits", `Fits (${data.fits.length})`], ["geometry", data.geometry.length ? `Geometry (${data.geometry.length})` : "Insertion & access"], ["coupon", "Coupon measurements"]]) {
    if (!tabs.includes(view)) continue;
    const btn = document.createElement("button");
    btn.className = "inspection-launch";
    btn.dataset.view = view;
    btn.textContent = label;
    btn.onclick = () => openInspection(view);
    inspectionLinks.append(btn);
  }
  if (inspectionView) {
    inspectionTitle.textContent = viewNames[inspectionView];
    inspectionTabs.innerHTML = tabs.map(view => `<button type="button" data-view="${view}" aria-pressed="${view === inspectionView}">${view === "summary" ? "Summary" : viewNames[view]}</button>`).join("");
    inspectionTabs.onclick = e => { if (e.target.dataset.view) openInspection(e.target.dataset.view); };
    inspectionBody.innerHTML = inspectionContent(inspectionView, data);
    inspectionBody.scrollTop = 0;
    wireInspection(data);
  }
  drawInspection(st, data);
  fitNavigation();
  if (reframe) resize(true);
}

auditBtn.onclick = () => {
  if (inspectionView === "summary" || inspectionView && !inspectionTabs.querySelector('[data-view="summary"]')) closeInspection(true);
  else openInspection("summary");
};
document.getElementById("inspection-close").onclick = () => closeInspection(true);
inspection.onkeydown = e => { if (e.key === "Escape") closeInspection(true); };

const gateNames = {diagram_first:"Concept diagram", spec_valid:"Guide spec", plain_language:"Plain language",
  assembly:"Assembly geometry", models_lod:"Model detail", print_clearance:"Printed clearances",
  parts_gated:"Parts gated", fits:"Fits", screw_engagement:"Screw engagement", optics:"Optics", physics:"Physics"};

function summaryContent() {
  return reviewChecks.map(({id, status, detail, send_to}) => {
    const partsList = id === "parts_gated" && bomGates.length ? `<ul>${bomGates.map(row =>
      `<li>${escape(row.part)} ${verdict(row.status)} ${row.label !== "UNKNOWN" ? evidence(row.label) : ""}${row.reason ? `<p>${escape(row.reason)}</p>` : ""}</li>`).join("")}</ul>` : "";
    return `<details class="audit-row audit-gate" data-gate="${escape(id)}"><summary>${escape(gateNames[id] || words(id))} ${verdict(status)}</summary><p>${escape(detail)}</p>${status === "PASS" ? "" : `<p class="audit-muted">Send to ${escape(send_to)}</p>`}${partsList}</details>`;
  }).join("") +
    (measurements.length ? `<h3>Measurements to take</h3>${measurements.map(row => `<div class="audit-row"><div class="audit-title">${escape(row.what)} ${verdict(row.status)}</div><p>Use ${escape(row.tool)}</p><p class="audit-muted">Record as <code>${escape(row.key)}</code></p></div>`).join("")}` : "") +
    (warnings.length ? `<details class="math"><summary>Review notes (${warnings.length})</summary><ul>${warnings.map(w => `<li>${escape(w)}</li>`).join("")}</ul></details>` : "");
}
const hasRayPath = ray => ray.points_mm?.length > 1;
const pupilRay = ray => ray.branch === "display" && ray.sampling === "pupil_target";

function sideRayDiagram(rays, results) {
  const required = rays.filter(pupilRay);
  const chief = required.find(r => r.sample === "chief" && r.field_mm?.every(v => v === 0) && r.points_mm.length === 5);
  if (!chief) return "";
  const eye = required.filter(r => r.eye_center_mm?.every((v, i) => v === chief.eye_center_mm[i]));
  const byField = [...eye].sort((a, b) => a.field_mm[0] - b.field_mm[0]);
  const fields = [chief.field_mm, byField[0]?.field_mm, byField.at(-1)?.field_mm].filter(Boolean);
  const [display, lens, back, splitter, pupil] = chief.points_mm.map(p => new THREE.Vector3(...p));
  const outgoing = splitter.clone().sub(back).normalize(), fold = pupil.clone().sub(splitter).normalize();
  const transverse = fold.clone().addScaledVector(outgoing, -fold.dot(outgoing)).normalize();
  const paths = eye.filter(r => r.points_mm.length === 5 && ["left", "chief", "right"].includes(r.sample) &&
    fields.some(field => field.every((v, i) => v === r.field_mm[i])));
  const xs = [28, 89, 100, 164, 244], origins = [display, lens, back, splitter, pupil];
  const offsets = paths.map(ray => ray.points_mm.map((point, i) => {
    const axis = i === 4 ? outgoing : transverse;
    return new THREE.Vector3(...point).sub(origins[i]).dot(axis);
  }));
  const scale = 25 / Math.max(1, ...offsets.flat().map(Math.abs));
  const axisY = 73, dimY = 112;
  const labels = [[28, "Display"], [94, "Lens"], [164, "Splitter"], [244, "Eye"]];
  const inputs = results.inputs || {};
  const lengths = [[28, 94, inputs.spacing_mm?.value, "Spacing"], [94, 164, inputs.splitter_gap_mm?.value, "Lens gap"],
    [164, 244, inputs.eye_relief_mm?.value, "Eye relief"]];
  return `<svg class="ray-diagram" viewBox="0 0 272 145" role="img" aria-label="Unfolded ray schematic. Distances are not to scale." font-size="11" fill="currentColor">
    ${results.image_kind === "virtual" ? '<path d="M90 19 H22 l5 -4 m-5 4 l5 4" fill="none" stroke="currentColor"/><text x="98" y="22">Toward virtual image</text>' : ""}
    ${labels.map(([x, name]) => `<text x="${x}" y="40" text-anchor="middle">${name}</text>`).join("")}
    <g fill="none" stroke="currentColor"><path d="M11 ${axisY} H260" stroke-dasharray="4 3" opacity=".58"/>
    <path d="M28 45 V101 M153 84 L175 62" stroke-width="2"/>
    <path d="M94 45 Q78 73 94 101 Q111 73 94 45 Z" fill="var(--panel)"/>
    <path d="M232 73 Q244 61 256 73 Q244 85 232 73 Z M244 67 V79" fill="var(--panel)"/></g>
    ${paths.map((ray, i) => `<polyline points="${offsets[i].map((dy, j) => `${xs[j]},${(axisY - scale * dy).toFixed(2)}`).join(" ")}" class="${ray === chief ? "ray-pass" : "ray-field"}"
      fill="none" stroke="currentColor" stroke-width="${ray.sample === "chief" ? 1.35 : .85}" stroke-dasharray="${ray.sample === "chief" ? "" : "3 2"}" opacity="${ray.sample === "chief" ? 1 : .72}"/>`).join("")}
    ${lengths.map(([a, b, value, name]) => `<path d="M${a} ${dimY - 4} v8 M${a} ${dimY} H${b} M${b} ${dimY - 4} v8" fill="none" stroke="currentColor" opacity=".68"/>
      <text x="${(a + b) / 2}" y="126" text-anchor="middle">${name}<tspan x="${(a + b) / 2}" dy="12">${value == null ? "" : escape(mm(value))}</tspan></text>`).join("")}
  </svg><p class="audit-muted">Unfolded view. The splitter turns the path 90°. Solid lines are chief rays through the pupil centre. Dashed lines go to its edges.</p>`;
}

const opticsNames = {efl_mm:"Effective focal length", bfl_mm:"Back focal length", radius1_mm:"Front lens radius",
  radius2_mm:"Rear lens radius", lens_index:"Lens refractive index", center_thickness_mm:"Lens centre thickness",
  h1_from_v1_mm:"Front principal plane", v2_minus_h2_mm:"Rear principal plane",
  s_mm:"Display distance from the front principal plane", e_mm:"Path from the rear principal plane to the eye",
  eye_demand_d:"Focus required at the eye", lens_demand_d:"Focus required at the lens", image_from_eye_mm:"Signed image distance from the eye",
  eye_demand_bounds_d:"Focus range at the eye", vignetting_fraction:"Fraction of eye-targeted rays blocked", plate_shift_mm:"See-through image shift"};
const opticsUnit = key => key.endsWith("_mm") ? "mm" : key.endsWith("_d") ? "D" : key.endsWith("_deg") ? "°" : "";
function opticalMath(formulas, r, rays) {
  const inputs = r.inputs || {};
  const name = key => opticsNames[key] || words(key.replace(/_(mm|d|deg)$/, ""));
  const v = key => inputs[key]?.value ?? r[key];
  const x = key => n(v(key));
  const substitutions = {
    efl_mm: () => r.model === "thin" ? x("focal_length_mm") :
      `n = ${x("lens_index")}, R₁ = ${x("radius1_mm")} mm, R₂ = ${x("radius2_mm")} mm, t = ${x("center_thickness_mm")} mm`,
    s_mm: () => `${x("spacing_mm")} + (${x("lens_seat_mm")}) + (${x("h1_from_v1_mm")})`,
    e_mm: () => `${x("splitter_gap_mm")} − (${x("lens_seat_mm")}) + (${x("v2_minus_h2_mm")}) + ${x("eye_relief_mm")}`,
    lens_demand_d: () => `1000 × (${x("efl_mm")} − ${x("s_mm")}) ÷ (${x("s_mm")} × ${x("efl_mm")})`,
    eye_demand_d: () => `${x("lens_demand_d")} ÷ (1 + ${x("e_mm")} × ${x("lens_demand_d")} ÷ 1000)`,
    image_from_eye_mm: () => `1000 ÷ (${x("eye_vergence_d")})`,
    required_rail_travel_mm: () => `${n(r.required_rail_settings_mm?.[1])} − ${n(r.required_rail_settings_mm?.[0])}`,
  };
  const required = rays.filter(pupilRay), failed = required.filter(ray => ray.verdict === "FAIL").length;
  const steps = formulas.filter(f => f.name !== "rays" && !f.name.startsWith("lens_stop_")).map(f => {
    const numbers = f.name.startsWith("vignetting_") ? `${failed} blocked ÷ ${required.length} eye-targeted samples` :
      substitutions[f.name]?.() || f.inputs.filter(key => v(key) != null).map(key =>
        `${name(key)} = ${mm(v(key), opticsUnit(key))}`).join(" · ");
    return [name(f.name), f.expression, numbers, f.value, f.unit, f.label];
  });
  return maths(mathsSteps(steps), Object.entries(inputs).map(([key, input]) => ({...input, name:name(key), unit:opticsUnit(key)})));
}
function opticalContent() {
  const {results:r = {}, rays = [], formulas = []} = optics, inputs = r.inputs || {};
  const required = rays.filter(pupilRay);
  const passing = required.filter(ray => ray.verdict === "PASS");
  const missed = required.filter(ray => ray.verdict === "FAIL");
  const clips = group => [...new Set(group.map(ray => ray.clipped_at).filter(Boolean))].map(c => escape(words(c))).join(", ");
  const exploratory = rays.filter(ray => ray.sampling === "lens_stop" && ray.clipped_at);
  const clearances = passing.flatMap(ray => Object.entries(ray.margins_mm || {})
    .filter(([surface, margin]) => surface !== "pupil" && Number.isFinite(margin)).map(([, margin]) => margin));
  const window = [inputs.acceptance_min_d?.max, inputs.acceptance_max_d?.min];
  const travel = r.allowed_spacing_mm?.every(Number.isFinite) ? r.allowed_spacing_mm[1] - r.allowed_spacing_mm[0] : null;
  const stock = r.stock_adjustment, sweep = r.tolerance_sweep, fitted = r.individual_adjustment;
  const focus = [datum("Display to lens spacing", inputs.spacing_mm?.value),
    datum(r.image_kind === "virtual" ? "Virtual image distance from eye" : "Image distance from eye", Number.isFinite(r.image_from_eye_mm) ? Math.abs(r.image_from_eye_mm) : r.image_from_eye_mm),
    datum("Eye demand band", r.eye_demand_bounds_d, "D"), datum("Acceptance window", window.every(Number.isFinite) ? window : null, "D"),
    datum("Allowed spacing", r.allowed_spacing_mm), datum("Allowed travel across that window", travel), datum("Required rail travel", r.required_rail_travel_mm)].join("");
  return `<div class="audit-row"><div class="audit-title">${verdict(optics.verdict)} ${evidence(optics.label)}</div>${missing(optics.missing_inputs)}
    ${r.issues?.map(i => `<p>${escape(i)}</p>`).join("") || ""}
    ${required.length ? `<p><b>${passing.length === required.length ? `All ${required.length} rays aimed at the eye reach it` :
      `${passing.length} of ${required.length} rays aimed at the eye reach it`}.</b>${missed.length ? ` ${missed.length} blocked${clips(missed) ? ` at ${clips(missed)}` : ""}.` : ""}
      ${clearances.length ? `${passing.length === required.length ? "Smallest clearance" : "Smallest clearance on the passing rays"} at the lens or splitter is ${escape(mm(Math.min(...clearances)))}.` : ""}</p>` : ""}
    ${rays.some(ray => hasRayPath(ray) && (pupilRay(ray) || ray.branch === "see_through")) ? `<p><button id="ray-toggle" aria-pressed="${raysVisible}">Show rays in 3D</button></p>` : ""}
    ${sideRayDiagram(rays, r)}
    ${focus ? `<dl class="math">${focus}</dl>` : ""}
    ${stock ? `<p><b>Stock focus travel</b> ${verdict(stock.verdict)} ${evidence(stock.label)}</p>
      <dl>${datum("Required travel", stock.required_rail_travel_mm)}${datum("Target setting range", stock.required_rail_settings_mm)}</dl>` : ""}
    ${fitted ? `<p><b>Focus with recorded lens and pupil datums</b> ${verdict(fitted.verdict)} ${evidence(fitted.label)}</p>
      <dl>${datum("Target setting", fitted.results.target_spacing_mm)}</dl>` : ""}
    ${sweep ? `<p><b>Installed alignment corners</b> ${verdict(sweep.verdict)}</p>
      <dl>${datum("Traced corners", sweep.corners, "")}${datum("Smallest ray clearance", sweep.worst?.margin_mm)}</dl>` : ""}
    ${opticalMath(formulas, r, rays)}
    ${exploratory.length ? `<details class="math"><summary>Exploratory rays through the lens opening</summary><p>These rays test the lens opening. They are aimed at points on the lens, so some miss the eye by design. ${exploratory.length} stopped at ${clips(exploratory)}.</p></details>` : ""}</div>`;
}

function inspectionContent(view, data) {
  switch (view) {
    case "summary": return summaryContent();
    case "fits": return data.fits.map((fit, i) => {
      const dims = fitDimensions(fit);
      const status = fit.verdict === "FAIL" ? "FAIL" : dims.some(d => d.play_limit == null) ? "TODO" : fit.verdict;
      const measured = Object.entries(fit.finished_inspection || {}).map(([axis, row]) =>
        `<p><b>Finished opening${axis === "size" ? "" : " " + escape(words(axis))}</b> ${verdict(row.verdict)} ${evidence(row.label)}</p>
        ${clearanceBar({name:"", ...row}, row.verdict)}`).join("");
      const mesh = fit.mesh_capture;
      const retain = fit.retention;
      const retention = !retain ? "" : "capture_ok" in retain ?
        `<p><b>Retaining overlap</b> ${verdict(retain.capture_ok == null ? "UNKNOWN" : retain.capture_ok ? "PASS" : "FAIL")} ${evidence(retain.label)}</p>
        <p>${escape(mm(retain.min))} minimum overlap · ${escape(mm(retain.min_overlap_mm))} required</p>` :
        `<p><b>Retention surface</b> ${verdict(retain.verdict)} ${evidence(retain.label)}</p>${clearanceBar({...retain, floor:retain.floor_mm}, retain.verdict)}${fitMath(retain)}`;
      return `<article class="audit-row fit-item" data-fit="${i}">
      <div class="audit-title">${escape(fit.feature)} ${verdict(status)} ${evidence(fit.label)}</div>
      <p>${escape(fit.parts?.map(partName).join(" + "))}</p>
      ${dims.map(d => clearanceBar(d, fit.cad_verdict || status)).join("")}${measured}${fit.error ? `<p>${escape(fit.error)}</p>` : ""}
      ${mesh ? `<p><b>Minimum mesh lip overlap</b> ${escape(mm(mesh.minimum_overlap_mm))} ${verdict(mesh.verdict)} ${evidence(mesh.label)}</p>` : ""}
      ${fit.play_limit_basis ? `<details class="math"><summary>Play limit basis</summary><p>${escape(fit.play_limit_basis)}</p></details>` : ""}
      ${retention}
      ${fitMath(fit)}<button type="button" class="fit-highlight" aria-label="Highlight mating features for ${escape(fit.feature)}" aria-pressed="false">Highlight mating features</button></article>`;
    }).join("");
    case "optics": return opticalContent();
    case "geometry": return `<div class="audit-row">
      ${data.paths.length ? '<button id="insertion-play">Play insertion path</button> ' : ""}
      ${data.zones.length ? `<button id="access-toggle" aria-pressed="${accessVisible}">Show access volumes</button>` : ""}
      ${accessVisible && data.zones.length ? `<p>${data.zones.map(z => escape(z.name)).join(" · ")}</p>` : ""}
      ${data.geometry.map(f => `<article class="audit-row"><div class="audit-title">${escape(findingNames[f.code])} ${verdict(f.level === "error" ? "FAIL" : "TODO")}</div>
        ${f.zone ? `<p>${escape(f.zone)}</p>` : ""}<p>${escape(f.message)}</p>${f.value_mm == null ? "" : `<p class="audit-muted">${escape(mm(f.value_mm))}</p>`}</article>`).join("")}</div>`;
    case "screws": return data.screws.map(screwCard).join("");
    case "physics": return physicsRecords.map(structuralCard).join("");
    case "coupon": {
      const {form} = data.coupon;
      return `<p>${(form.instructions || []).map(escape).join(" ")}</p><ol>${form.measurements.map(m => `<li class="coupon-entry"><b>${escape(words(m.feature))} · ${escape(mm(m.nominal_mm))}</b><p>${escape(m.instruction)}</p><code>${escape(m.id)}</code></li>`).join("")}</ol>`;
    }
  }
}

function wireInspection(data) {
  const st = SPEC.steps[step];
  const ray = document.getElementById("ray-toggle"), access = document.getElementById("access-toggle");
  if (ray) ray.onclick = () => {
    raysVisible = !raysVisible;
    ray.setAttribute("aria-pressed", raysVisible);
    drawInspection(st, data);
    resize(true, true);
  };
  if (access) access.onclick = () => {
    accessVisible = !accessVisible;
    openInspection("geometry");
    document.getElementById("access-toggle")?.focus();
  };
  document.getElementById("insertion-play")?.addEventListener("click", () => playInsertion(data.paths));
  for (const item of inspectionBody.querySelectorAll("[data-fit]")) {
    const fit = data.fits[Number(item.dataset.fit)], button = item.querySelector(".fit-highlight");
    item.onpointerenter = e => { if (e.pointerType !== "touch") { hoveredFit = fit; updateFitHighlight(); } };
    item.onpointerleave = () => { hoveredFit = null; updateFitHighlight(); };
    button.onfocus = () => { hoveredFit = fit; updateFitHighlight(); };
    button.onblur = () => { hoveredFit = null; updateFitHighlight(); };
    button.onclick = () => { pinnedFit = pinnedFit === fit ? null : fit; hoveredFit = null; updateFitHighlight(); };
    item.onclick = e => { if (!e.target.closest("button, details, a")) button.click(); };
  }
}

const auditLayer = new THREE.Group(), fitLayer = new THREE.Group();
scene.add(auditLayer, fitLayer);
let inspectionPoints = [], auditCallouts = [], fitUpdates = [];
const markerColors = ["#e83b89", "#04a8bf"];
function clearLayer(layer) {
  for (const obj of layer.children) {
    obj.geometry.dispose();
    obj.material.dispose();
  }
  layer.clear();
}
function segments(layer, vectors, color, opacity = 1) {
  if (!vectors.length) return;
  const lines = new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(vectors),
    new THREE.LineBasicMaterial({color, opacity, transparent:opacity < 1, depthTest:false, toneMapped:false}));
  lines.renderOrder = 102;
  layer.add(lines);
}
function marker(layer, position, color, radius, ring = false) {
  const geometry = ring ? new THREE.TorusGeometry(radius, radius * .15, 8, 24) : new THREE.SphereGeometry(radius, 12, 8);
  const mesh = new THREE.Mesh(geometry, new THREE.MeshBasicMaterial({color, depthTest:false, toneMapped:false}));
  mesh.position.copy(position);
  mesh.renderOrder = 103;
  layer.add(mesh);
  return mesh;
}
function activeMates() { return SPEC.steps.slice(0, step + 1).flatMap(st => st.mates || []); }
function fitPorts(fit) {
  const owner = parts[fit.parts?.[0]];
  return owner && modelFor(owner.spec)?.fits?.find(f => f.feature === fit.feature)?.ports || [];
}
function fitMates(fit, mates) {
  const [owner, ...others] = fit.parts || [], ports = fitPorts(fit);
  return mates.filter(mate => {
    if (typeof mate.to !== "string" || !mate.to.includes(":")) return false;
    const [target, port] = mate.to.split(":");
    const matches = (seat, other) => ports.includes(seat) || !ports.length && (seat === fit.feature || others.includes(other));
    return target === owner && matches(port, mate.part) || mate.part === owner && matches(mate.port, target);
  });
}
function updateFitHighlight() {
  clearLayer(fitLayer);
  fitUpdates = [];
  const fit = hoveredFit || pinnedFit;
  const current = stepEvidence(SPEC.steps[step]).fits;
  for (const item of inspectionBody.querySelectorAll("[data-fit]")) {
    const row = current[Number(item.dataset.fit)];
    item.dataset.active = !!fit && fit === row;
    item.querySelector(".fit-highlight").setAttribute("aria-pressed", !!pinnedFit && pinnedFit === row);
  }
  if (fit?.parts?.length) {
    const [owner] = fit.parts, part = parts[owner];
    const featurePorts = fitPorts(fit);
    const anchors = new Set();
    for (const mate of fitMates(fit, activeMates())) {
      anchors.add(`${mate.part}:${mate.port}`);
      anchors.add(mate.to);
    }
    if (![...anchors].some(a => a.startsWith(`${owner}:`))) for (const port of featurePorts) anchors.add(`${owner}:${port}`);
    if (!anchors.size && part && portInfo(part, fit.feature)) anchors.add(`${owner}:${fit.feature}`);
    const exact = new Set();
    for (const ref of anchors) {
      const [id, port] = ref.split(":"), p = parts[id];
      if (!p?.obj.visible || !portInfo(p, port)) continue;
      exact.add(id);
      const color = markerColors[Number(id !== owner)];
      const ring = marker(fitLayer, anchorWorld(ref), color, id === owner ? 2 : 3, true);
      const update = () => {
        ring.position.copy(anchorWorld(ref)).addScaledVector(portDirection(ref), .14);
        ring.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, 1), portDirection(ref));
      };
      update(); fitUpdates.push(update);
    }
    for (const id of fit.parts.filter(id => !exact.has(id))) {
      const obj = parts[id]?.obj;
      if (!obj?.visible) continue;
      const box = new THREE.BoxHelper(obj, markerColors[Number(id !== owner)]);
      box.material.depthTest = false;
      box.material.toneMapped = false;
      box.renderOrder = 102;
      fitLayer.add(box);
      fitUpdates.push(() => box.update());
    }
  }
  labelsDirty = true;
}
function insertionPaths(st) {
  const explicit = st.insert_dir || {};
  const ids = new Set([...expand(st.add), ...Object.keys(explicit)]);
  const paths = [];
  for (const id of ids) {
    const part = parts[id];
    if (!part?.obj.visible || !part.spec) continue;
    const target = st.mates?.find(m => m.part === id)?.to;
    const raw = explicit[id] || part.spec.insert_dir;
    let direction;
    if (Array.isArray(raw)) direction = new THREE.Vector3(...raw);
    else if (typeof target === "string" && target.includes(":")) {
      const [id, name] = target.split(":"), p = parts[id];
      const normal = p && portInfo(p, name)?.dir;
      if (normal) {
        const q = anim.find(a => a.obj === p.obj)?.qTo || p.obj.quaternion;
        direction = new THREE.Vector3(...normal).applyQuaternion(q).negate();
      }
    }
    if (!direction?.lengthSq()) continue;
    const travel = st.insert_travel?.[id] ?? part.spec.insert_travel ?? SPEC.insert_travel ?? 10;
    if (Number.isFinite(travel) && travel > 0) paths.push({obj:part.obj, offset:direction.normalize().multiplyScalar(-travel)});
  }
  return paths;
}
function playInsertion(paths) {
  const previous = anim;
  for (const a of previous) {
    a.obj.position.copy(a.to);
    a.obj.quaternion.copy(a.qTo);
    setOpacity(a.obj, faded(a.opacity));
  }
  anim = paths.map(({obj, offset}) => {
    const to = obj.position.clone(), qTo = obj.quaternion.clone();
    return {obj, from:to.clone().add(offset), to, qFrom:qTo, qTo, t0:performance.now(), dur:1100};
  });
  labelsDirty = true;
}
function drawAccessVolume(zone) {
  const endpoint = ref => {
    if (Array.isArray(ref)) return new THREE.Vector3(...ref);
    const offset = ref?.offset_mm ?? 0;
    ref = ref?.port ?? ref;
    if (typeof ref !== "string") return null;
    const [id, port] = ref.split(":"), part = parts[id];
    const info = part && portInfo(part, port);
    if (!info) return null;
    const a = anim.find(a => a.obj === part.obj);
    const local = new THREE.Vector3(...info.at).addScaledVector(new THREE.Vector3(...info.dir), offset);
    return a ? local.applyQuaternion(a.qTo).add(a.to) : part.obj.localToWorld(local);
  };
  const start = endpoint(zone.start), end = endpoint(zone.end);
  if (!start || !end || !start.distanceToSquared(end)) return;
  const length = start.distanceTo(end);
  if (!zone.size && !zone.radius) return;
  const geo = zone.size ? new THREE.BoxGeometry(zone.size[0], length, zone.size[1]) :
    new THREE.CylinderGeometry(zone.end_radius ?? zone.radius, zone.radius, length, 26);
  const normal = end.clone().sub(start).normalize();
  const up = new THREE.Vector3(0, 1, 0), axis = up.clone().cross(normal).normalize();
  if (!axis.lengthSq()) axis.x = 1;
  const spin = new THREE.Quaternion().setFromAxisAngle(up, (zone.roll || 0) * D2R);
  const orient = new THREE.Quaternion().setFromAxisAngle(axis, up.angleTo(normal)).multiply(spin);
  const ghost = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({color:"#087a9f", transparent:true, opacity:.28, depthWrite:false, side:THREE.DoubleSide}));
  ghost.position.copy(start).lerp(end, .5);
  ghost.quaternion.copy(orient);
  auditLayer.add(ghost);
  ghost.updateMatrixWorld();
  inspectionPoints.push(...corners(new THREE.Box3().setFromObject(ghost)));
  auditCallouts.push({at:ghost.position.toArray(), text:zone.name, color:"blue"});
}
function beamCases(st) {
  const declared = structuralRecords(st).filter(row => row.check === "cantilever" && row.anchors);
  const point = value => {
    if (Array.isArray(value)) return new THREE.Vector3(...value);
    const [id, port] = value.split(":"), part = parts[id];
    return part && (portInfo(part, port) || part.spec.anchors?.[port]) ? anchorWorld(value, true) : null;
  };
  const cases = declared.flatMap(({anchors:a, result}) => {
    const part = parts[a.part], start = point(a.support), tip = point(a.tip), loadAt = point(a.load.at);
    const bend = result.tip_deflection;
    if (!part?.obj.visible || !start || !tip || !loadAt || !Number.isFinite(bend?.max)) return [];
    return [{part, start, tip, loadAt, dir:new THREE.Vector3(...a.load.dir).normalize(),
      deflection:bend.max, label:bend.label, name:partName(a.part)}];
  });
  // Authored step chips carry the displayed deflection range on older guides.
  for (const text of structuralChecks(st)) {
    const match = text.match(/^(.+?) (?:bend|deflection) ([\d.]+)(?:\s*[–−-]\s*([\d.]+))? mm\s*\(([A-Z]+)\)$/i);
    if (!match) continue;
    const [, name, lo, hi, label] = match;
    const hasName = value => String(value || "").toLowerCase().split(/[^a-z0-9]+/).includes(name.toLowerCase());
    const part = expand(st.highlight).map(id => parts[id]).find(p => p &&
      [p.spec.id, p.spec.label, modelFor(p.spec)?.label].some(hasName));
    if (!part || declared.some(row => row.anchors.part === part.spec.id)) continue;
    const mates = activeMates();
    const root = mates.findLast(m => m.part === part.spec.id)?.port;
    const support = portInfo(part, root)?.at;
    if (!support) continue;
    const child = mates.findLast(m => m.to?.startsWith(`${part.spec.id}:`) && parts[m.part]?.obj.visible &&
      (st.forces || []).some(f => String(f.label || "").includes(partName(m.part)) || String(f.label || "").toLowerCase().startsWith(m.part)));
    const load = (st.forces || []).find(f => hasName(f.label) || f.at?.startsWith?.(`${part.spec.id}:`)) ||
      (child && st.forces.find(f => String(f.label || "").toLowerCase().startsWith(child.part)));
    if (!load || typeof load.at !== "string" && !Array.isArray(load.at) || !Array.isArray(load.dir)) continue;
    const tip = child ? anchorWorld(child.to) : new THREE.Vector3(...resolvePt(load.at));
    cases.push({part, start:part.obj.localToWorld(new THREE.Vector3(...support)), tip, dir:new THREE.Vector3(...load.dir).normalize(),
      deflection:Number(hi || lo), label, name});
  }
  return cases;
}
function drawBends(st) {
  for (const {part, start, tip, loadAt, dir, deflection, name, label} of beamCases(st)) {
    const axis = tip.clone().sub(start), lengthSq = axis.lengthSq();
    if (!lengthSq) continue;
    const displacement = t => deflection * BEND_SCALE * t * t * (3 - t) / 2;
    const curve = [];
    for (let i = 0; i < 24; i++) for (const t of [i / 24, (i + 1) / 24]) {
      curve.push(start.clone().addScaledVector(axis, t).addScaledVector(dir, displacement(t)));
    }
    segments(auditLayer, curve, "#d23183");
    part.obj.traverse(mesh => {
      if (!mesh.isMesh || mesh.userData.decal) return;
      const geo = new THREE.EdgesGeometry(mesh.geometry);
      const vertices = geo.attributes.position;
      for (let i = 0; i < vertices.count; i++) {
        const p = new THREE.Vector3().fromBufferAttribute(vertices, i).applyMatrix4(mesh.matrixWorld);
        const t = THREE.MathUtils.clamp(p.clone().sub(start).dot(axis) / lengthSq, 0, 1);
        p.addScaledVector(dir, displacement(t));
        vertices.setXYZ(i, p.x, p.y, p.z);
      }
      auditLayer.add(new THREE.LineSegments(geo, new THREE.LineBasicMaterial({color:"#d23183", transparent:true,
        opacity:.55, depthWrite:false, depthTest:false, toneMapped:false})));
    });
    const end = curve.at(-1);
    inspectionPoints.push(start, end);
    if (loadAt) marker(auditLayer, loadAt, "#d23183", .8);
    auditCallouts.push({at:end.toArray(), text:`${name} ${mm(deflection)} ${label} · shown at ${BEND_SCALE}×`, color:"red"});
  }
}
function drawInspection(st, data = stepEvidence(st)) {
  clearLayer(auditLayer);
  inspectionPoints = [];
  auditCallouts = [];
  updateFitHighlight();
  if (st.kit) return;
  for (const finding of data.geometry) {
    const points = (finding.points || []).map(p => new THREE.Vector3(...p));
    const color = finding.level === "error" ? "#e73955" : "#db6e0d";
    points.forEach(p => marker(auditLayer, p, color, 1.25));
    if (points.length === 2) segments(auditLayer, points, color);
    if (points.length) {
      inspectionPoints.push(...points);
      auditCallouts.push({at:points[0].toArray(), text:findingNames[finding.code] || words(finding.code), color:"red"});
    }
  }
  if (accessVisible && inspectionView === "geometry") data.zones.forEach(drawAccessVolume);
  if (bendVisible) drawBends(st);
  if (raysVisible && optics) {
    const bundles = new Map();
    const stops = new Map();
    for (const ray of (optics.rays || []).filter(r => hasRayPath(r) && (pupilRay(r) || r.branch === "see_through"))) {
      const key = ray.clipped_at ? "clipped" : ray.branch === "see_through" ? "scene" : "display";
      const representative = ray.sample === "chief" || ray.branch === "see_through";
      const group = `${key}:${representative}`;
      if (!bundles.has(group)) bundles.set(group, []);
      const points = ray.points_mm.map(p => new THREE.Vector3(...p));
      if (ray.clipped_at && (representative || !stops.has(ray.clipped_at))) stops.set(ray.clipped_at, points.at(-1));
      inspectionPoints.push(...points);
      for (let i = 1; i < points.length; i++) bundles.get(group).push(points[i - 1], points[i]);
    }
    const colors = {display:"#0aa3a7", clipped:"#f48720", scene:"#6974f1"};
    for (const [group, points] of bundles) {
      const [key, representative] = group.split(":");
      segments(auditLayer, points, colors[key], representative === "true" ? .94 : .25);
    }
    for (const point of stops.values()) marker(auditLayer, point, colors.clipped, .65);
  }
  if (data.coupon && inspectionView === "coupon") data.coupon.form.measurements.forEach((m, i) => {
    if (portInfo(parts[data.coupon.id], m.id)) auditCallouts.push({at:`${data.coupon.id}:${m.id}`, text:String(i + 1), color:"coupon-number"});
  });
  prepareCallouts(st);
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
let frameWidth, frameHeight, area, viewFocus, callouts = [], insets = [], labelsDirty = true;
function corners({min, max}) {
  return [min.x, max.x].flatMap(x => [min.y, max.y].flatMap(y => [min.z, max.z].map(z => new THREE.Vector3(x, y, z))));
}
function partCorners(obj) {
  return obj.userData.corners ||= corners(obj.userData.bounds);
}
function stepFocus(st, {visible, primary, emphasis, points}) {
  const normals = [];
  const face = ref => {
    const [id, name] = String(ref).split(":");
    return parts[id]?.obj.visible && portInfo(parts[id], name)?.dir && normals.push(portDirection(ref));
  };
  for (const label of st.callouts || []) face(label.at);
  if (!normals.length) for (const mate of st.mates || []) face(mate.to);
  for (const {userData, geometry} of extras) {
    if (userData.wirePoints && (userData.framed || !(geometry instanceof THREE.TubeGeometry))) points.push(...userData.wirePoints);
  }
  for (const label of st.callouts || []) {
    if (Array.isArray(label.at)) {
      const point = new THREE.Vector3(...label.at);
      // Stray legacy absolute labels shouldn't zoom out from the working parts.
      const box = new THREE.Box3().setFromPoints(points);
      if (box.distanceToPoint(point) < extent(box) * .25) points.push(point);
    }
  }
  const moves = extras.map(o => o.userData.move).filter(Boolean);
  const view = {points, normals, moves, primary, emphasis, shapes:[...visible].filter(id => parts[id].obj.visible)};
  return {...view, ...bestDirection(st, view)};
}

// ---- close-ups beside the main picture
const mainView = new THREE.Quaternion(), insetTitles = document.getElementById("insets");
function stepInsets(st, visible) {
  if (st.insets) return st.insets.map(inset => ({...inset}));
  // A wiring step shows the two rows of joints large, each with its own labels.
  const now = st._leads.filter(w => w.now && w.to && visible.has(refId(w.from)) && visible.has(refId(w.to)));
  const pairs = new Map();
  for (const lead of now) {
    const key = [refId(lead.from), refId(lead.to)].sort().join();
    pairs.set(key, [...pairs.get(key) || [], lead]);
  }
  const pair = [...pairs.values()].sort((a, b) => b.length - a.length)[0];
  if (!pair || pair.length < 2) return [];
  const rows = new Map();
  for (const lead of pair) for (const end of ["from", "to"]) {
    const id = refId(lead[end]), plug = lead.plugs.find(p => p.end === end);
    if (!rows.has(id)) rows.set(id, []);
    rows.get(id).push({ref:lead[end], out:plug ? new THREE.Vector3(...plug.dir) : portDirection(lead[end]),
      along:plug ? [new THREE.Vector3(...plug.at), new THREE.Vector3(...plug.at).addScaledVector(new THREE.Vector3(...plug.dir), 8)] :
        [anchorWorld(lead[end])]});
  }
  return [...rows].map(([id, joints]) => ({part:id, joints, text:shortName(id)}));
}
function insetCamera(inset) {
  const box = inset.area, aspect = (box.right - box.left) / (box.bottom - box.top), cam = inset.camera ||= new THREE.PerspectiveCamera();
  const center = new THREE.Vector3(), up = new THREE.Vector3(0, 1, 0);
  let toward, span;
  if (inset.joints) {
    const at = inset.joints.map(j => anchorWorld(j.ref)), all = [...at, ...inset.joints.flatMap(j => j.along)];
    new THREE.Box3().setFromPoints(all).getCenter(center);
    let row = new THREE.Vector3(1, 0, 0), far = 0;
    for (const p of at) for (const q of at) if (p.distanceTo(q) > far) { far = p.distanceTo(q); row = q.clone().sub(p).normalize(); }
    const out = inset.joints[0].out, side = row.clone().cross(out).normalize(), blocks = viewFocus.shapes.map(id => parts[id].obj);
    const ray = new THREE.Raycaster(), main = new THREE.Vector3(0, 0, 1).applyQuaternion(mainView);
    let best = Infinity;
    // Look along the joints from the side with the fewest things in the way.
    for (const tilt of [.6, -.6, 1, -1, .2, -.2]) {
      const dir = out.clone().multiplyScalar(Math.cos(tilt)).addScaledVector(side, Math.sin(tilt)).normalize();
      let hits = 0;
      for (const p of at) {
        ray.set(p.clone().addScaledVector(dir, 1.2), dir);
        ray.far = 60;
        if (ray.intersectObjects(blocks, true).length) hits++;
      }
      const score = hits + Math.abs(tilt) * .2 - dir.dot(main) * .6;
      if (score < best) { best = score; toward = dir; }
    }
    up.copy(row).cross(toward).normalize();
    if (up.dot(new THREE.Vector3(0, 1, 0).applyQuaternion(mainView)) < 0) up.negate();   // the same way up as the main picture
    span = Math.max(far * 1.7, 15 * Math.max(1, aspect));
  } else {
    center.copy(Array.isArray(inset.at) ? new THREE.Vector3(...inset.at) : anchorWorld(inset.at));
    toward = new THREE.Vector3(...(inset.from || [.6, .6, -.6])).normalize();
    if (Math.abs(toward.y) > .95) up.set(0, 0, -1);
    span = (inset.span || 30) * Math.max(1, aspect);
  }
  const distance = span / aspect / (2 * Math.tan(13 * D2R));
  Object.assign(cam, {fov:26, aspect, near:Math.max(.1, distance - (inset.depth || span)), far:6000});
  cam.up.copy(up);
  cam.position.copy(center).addScaledVector(toward, distance);
  cam.lookAt(center);
  cam.updateProjectionMatrix();
  cam.updateMatrixWorld(true);
}
function layoutInsets(left, top, right, bottom) {
  insetTitles.replaceChildren();
  if (!insets.length) return {left, top, right, bottom};
  const wide = right - left > 520, gap = 6, n = insets.length;
  const main = wide ? {left, top, right:left + (right - left) * .6, bottom} : {left, top, right, bottom:top + (bottom - top) * .58};
  insets.forEach((inset, i) => {
    inset.area = wide ? {left:main.right + gap, right, top:top + (bottom - top + gap) / n * i, bottom:top + (bottom - top + gap) / n * (i + 1) - gap} :
      {top:main.bottom + gap, bottom, left:left + (right - left + gap) / n * i, right:left + (right - left + gap) / n * (i + 1) - gap};
    const frame = document.createElement("div"), title = document.createElement("span"), a = inset.area;
    frame.className = "inset";
    frame.style.cssText = `left:${a.left}px;top:${a.top}px;width:${a.right - a.left}px;height:${a.bottom - a.top}px`;
    title.textContent = (inset.text || "").replace(/^./, c => c.toUpperCase());
    if (inset.text) frame.append(title);
    insetTitles.append(frame);
  });
  return main;
}
function drawInsets() {
  for (const inset of insets) {
    const {left, right, top, bottom} = inset.area, restore = [];
    const hide = o => { if (o.visible) { restore.push(o); o.visible = false; } };
    [grid, floor, bench, contacts].forEach(hide);
    for (const o of extras) if (o.userData.ghost || !inset.arrows && (o.userData.move || o.userData.turn || o.userData.arrow)) hide(o);
    if (inset.wires === false) for (const o of extras) if (o.userData.settled) hide(o);
    for (const [id, {obj}] of Object.entries(parts)) if (inset.hide?.includes(id) || inset.only && !inset.only.includes(id)) hide(obj);
    renderer.setViewport(left, frameHeight - bottom, right - left, bottom - top);
    renderer.setScissor(left, frameHeight - bottom, right - left, bottom - top);
    renderer.render(scene, inset.camera);
    restore.forEach(o => { o.visible = true; });
  }
  renderer.setViewport(0, 0, frameWidth, frameHeight);
}

function viewAxes(direction) {
  const side = camera.up.clone().cross(direction).normalize();
  if (!side.lengthSq()) side.x = 1;
  return {side, up:direction.clone().cross(side).normalize()};
}

const SURVEY_PIXELS = 96, surveyCamera = new THREE.OrthographicCamera();
const surveyTarget = new THREE.WebGLRenderTarget(SURVEY_PIXELS, SURVEY_PIXELS);
function surveyViews(directions, shapes, emphasis) {
  // Draw each candidate view small with one flat colour per part. Counting pixels shows which parts are
  // really visible and what covers them, which boxes cannot for rings, hooks and hollow housings.
  const restore = [], set = (obj, key, value) => { restore.push([obj, key, obj[key]]); obj[key] = value; };
  for (const o of scene.children) if (!o.isLight && !shapes.some(id => parts[id].obj === o)) set(o, "visible", false);
  shapes.forEach((id, i) => {
    const material = new THREE.MeshBasicMaterial({color:new THREE.Color().setRGB((i + 1) / 255, 0, 0), toneMapped:false, side:THREE.DoubleSide});
    parts[id].obj.traverse(o => {
      const clear = !emphasis.has(id) && eachMaterial(o).some(m => m.transparent && (m.userData.baseOpacity ?? m.opacity) < .6);
      if (o.isSprite || o.isLine || clear) set(o, "visible", false);
      else if (o.isMesh) set(o, "material", material);
    });
  });
  set(renderer.shadowMap, "autoUpdate", false);
  const box = new THREE.Box3();
  for (const id of emphasis) if (parts[id].obj.visible) box.expandByObject(parts[id].obj);
  const {center, radius} = box.getBoundingSphere(new THREE.Sphere());
  Object.assign(surveyCamera, {left:-radius, right:radius, top:radius, bottom:-radius, near:.1, far:4000});
  surveyCamera.updateProjectionMatrix();
  const draw = () => {
    const pixels = new Uint8Array(SURVEY_PIXELS ** 2 * 4);
    renderer.setRenderTarget(surveyTarget);
    renderer.clear();
    renderer.render(scene, surveyCamera);
    renderer.readRenderTargetPixels(surveyTarget, 0, 0, SURVEY_PIXELS, SURVEY_PIXELS, pixels);
    return pixels;
  };
  const views = directions.map(direction => {
    surveyCamera.position.copy(center).addScaledVector(direction, 2000);
    surveyCamera.lookAt(center);
    const all = draw(), others = shapes.filter(id => !emphasis.has(id)).map(id => parts[id].obj);
    for (const obj of others) obj.visible = false;
    const alone = others.length ? draw() : all;
    for (const obj of others) obj.visible = true;
    const full = {}, open = {}, cover = {};
    for (let i = 0; i < alone.length; i += 4) {
      const id = shapes[alone[i] - 1], front = shapes[all[i] - 1];
      if (!id) continue;
      full[id] = (full[id] || 0) + 1;
      if (front === id) open[id] = (open[id] || 0) + 1;
      else cover[front] = (cover[front] || 0) + 1;
    }
    return {direction, full, open, cover};
  });
  for (const [obj, key, value] of restore.reverse()) obj[key] = value;
  renderer.setRenderTarget(null);
  return views;
}

function bestDirection(st, {normals, moves, shapes, emphasis}) {
  const authored = st.camera || SPEC.camera, aim = st.target || SPEC.target || [0, 0, 0];
  // `view` fixes the side to look from. `camera` is only a preference, weighed against what can be seen.
  const preferred = (st.view ? new THREE.Vector3(...st.view) : authored
    ? new THREE.Vector3(...authored).sub(new THREE.Vector3(...aim))
    : new THREE.Vector3(.72, .77, -1)).normalize();
  const subjects = shapes.filter(id => emphasis.has(id));
  if (!subjects.length) return {direction:preferred, occluders:[]};
  const directions = [preferred];
  // Pick a side for the work in hand. A bench full of loose parts reads best from above.
  if (!st.view && subjects.length <= 8) for (const pitch of [.72, 1.6]) for (let i = 0; i < 8; i++) {
    const azimuth = (i + .5) * Math.PI / 4;
    directions.push(new THREE.Vector3(Math.cos(azimuth), pitch, Math.sin(azimuth)).normalize());
  }
  const views = surveyViews(directions, shapes, new Set(subjects));
  const most = Object.fromEntries(subjects.map(id => [id, Math.max(1, ...views.map(v => v.full[id] || 0))]));
  const mean = values => values.reduce((sum, v) => sum + v, 0) / Math.max(1, values.length);
  for (const view of views) {
    view.score = 1.1 * mean(subjects.map(id => (view.open[id] || 0) / Math.max(1, view.full[id] || 0))) +
      .75 * mean(subjects.map(id => (view.full[id] || 0) / most[id])) +
      view.direction.dot(preferred) * (authored ? .4 : .2) + .35 * mean(normals.map(n => view.direction.dot(n))) +
      .15 * mean(moves.map(dir => 1 - Math.abs(view.direction.dot(dir))));
  }
  const {direction, full, cover} = views.reduce((a, b) => b.score > a.score ? b : a);
  const total = Object.values(full).reduce((sum, v) => sum + v, 0);
  return {direction, occluders:Object.keys(cover).filter(id => cover[id] > total * .1)};
}

function chooseView(st) {
  const points = [...viewFocus.points, ...inspectionPoints], {direction} = viewFocus, {side, up} = viewAxes(direction);
  const threaded = new Set(activeMates().filter(m => modelFor(parts[m.part].spec)?.family === "retention_cord" &&
    parts[m.part].obj.visible).map(m => refId(m.to)));
  for (const o of extras) if (o.userData.turn) faceTurn(o, direction);
  for (const id of viewFocus.shapes) {
    const part = parts[id];
    part.seeThrough = !viewFocus.occluders.includes(id) || threaded.has(id) ? 0 : modelFor(part.spec)?.family === "glasses" ? .75 :
      st._visual.context.includes(id) || viewFocus.primary.has(id) ? .38 : .2;
    setFinish(part);
    if (!anim.some(a => a.obj === part.obj && a.reveal)) setOpacity(part.obj, restOpacity(part));
  }
  // Show a part at its start only where it stands clear of the seated part. The arrow stays either way.
  const flat = own => {
    const x = own.map(p => p.dot(side)), y = own.map(p => p.dot(up));
    return {left:Math.min(...x), right:Math.max(...x), top:Math.min(...y), bottom:Math.max(...y)};
  };
  for (const ghost of extras.filter(o => o.userData.ghost?.start)) {
    const {start, end} = ghost.userData.ghost, seat = flat(end);
    ghost.visible = overlap(flat(start), seat) < .45 * (seat.right - seat.left) * (seat.bottom - seat.top);
    if (ghost.visible) points.push(...start);
  }
  // Stand each wrong-way ghost beside the work so it never covers the right one.
  const across = points.map(p => p.dot(side)), edge = [Math.min(...across), Math.max(...across)];
  extras.filter(o => o.userData.ghost?.base).forEach((ghost, i) => {
    const {base, label} = ghost.userData.ghost;
    ghost.position.copy(base);
    ghost.updateMatrixWorld(true);
    const around = new THREE.Box3().setFromObject(ghost), own = corners(around), spread = own.map(p => p.dot(side));
    const gap = (edge[1] - edge[0]) * .08, right = i % 2 === 0;
    const shift = right ? edge[1] + gap - Math.min(...spread) : edge[0] - gap - Math.max(...spread);
    ghost.position.addScaledVector(side, shift);
    edge[right ? 1 : 0] = right ? Math.max(...spread) + shift : Math.min(...spread) + shift;
    label.at = around.getCenter(new THREE.Vector3()).addScaledVector(side, shift).toArray();
    points.push(...own.map(p => p.addScaledVector(side, shift)));
  });
  const target = new THREE.Box3().setFromPoints(points).getCenter(new THREE.Vector3());
  const focal = frameHeight / (2 * Math.tan(20 * D2R));
  const labelled = callouts.length > 0;
  const width = (area.right - area.left) * (labelled ? .70 : .82), height = (area.bottom - area.top) * (labelled ? .70 : .82);
  const local = points.map(point => {
    const delta = point.clone().sub(target);
    return {x:delta.dot(side), y:-delta.dot(up), z:delta.dot(direction)};
  });
  const front = Math.max(0, ...local.map(p => p.z)) + camera.near * 2;
  const slopes = distance => new THREE.Box2().setFromPoints(local.map(({x, y, z}) => new THREE.Vector2(x, y).divideScalar(distance - z)));
  // Bisect to the closest distance at which the projected work still fits inside the margin.
  let near = front, far = front + 4000;
  for (let i = 0; i < 40; i++) {
    const distance = (near + far) / 2, size = slopes(distance).getSize(new THREE.Vector2()).multiplyScalar(focal);
    if (size.x > width || size.y > height) near = distance; else far = distance;
  }
  const distance = Math.max(far, 6), center = slopes(distance).getCenter(new THREE.Vector2());
  return {position:target.clone().addScaledVector(direction, distance), target, fov:40,
    x:(area.left + area.right) / 2 - center.x * focal,
    y:(area.top + area.bottom) / 2 - center.y * focal};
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
  app.style.setProperty("--view-bottom", `${h - sidebar.offsetTop + 9}px`);
  const left = view.offsetLeft, top = view.offsetTop;
  const right = left + view.clientWidth, bottom = top + view.clientHeight;
  if (!viewFocus || right <= left || bottom <= top) return;
  const whole = [left, top, right, bottom].join();
  if (!force && !changed && area && area.whole === whole) return;
  area = {...layoutInsets(left, top, right, bottom), whole};
  gizmo.style.right = `${app.clientWidth - area.right}px`;
  gizmo.style.bottom = `${app.clientHeight - area.bottom}px`;
  camTo = chooseView(SPEC.steps[step]);
  mainView.setFromRotationMatrix(new THREE.Matrix4().lookAt(camTo.position, camTo.target, camera.up));
  insets.forEach(insetCamera);
  if (animate) {
    camFrom = {position:camera.position.clone(), target:controls.target.clone(), fov:camera.fov,
      x:camera.view ? w / 2 - camera.view.offsetX : (area.left + area.right) / 2,
      y:camera.view ? h / 2 - camera.view.offsetY : (area.top + area.bottom) / 2};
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
const shortName = id => {
  // "Seeed XIAO ESP32-S3 (rev 2)" is long for a picture; a guide can name its part with `short`.
  const {spec} = parts[id], family = modelFor(spec)?.family;
  return spec.short || {oled_panel:"the screen"}[family] || spec.label || id;
};
const wireEnd = (w, {at}) => typeof at === "string" && [w.from, w.to].includes(at.split("@")[0]);
function prepareCallouts(st) {
  labels.replaceChildren();
  // A pad's name also carries its wire's colour name, for readers who cannot tell the colours apart.
  const pads = (st.callouts || []).map(c => {
    const wire = (st.connect || []).find(w => w.label && wireEnd(w, c));
    return wire && !c.text.toLowerCase().includes(wire.label.toLowerCase()) ? {...c, text:`${c.text} · ${wire.label.toLowerCase()}`} : c;
  });
  const own = insets.flatMap(inset => [...(inset.callouts || []).map(c => ({...c, inset})),
    ...(inset.joints ? pads.filter(c => inset.joints.some(j => j.ref === String(c.at).split("@")[0])).map(c => ({...c, at:String(c.at).split("@")[0], inset})) : [])]);
  const moved = new Set(own.map(c => String(c.at)));
  const main = pads.filter(c => !moved.has(String(c.at).split("@")[0]));
  callouts = [...main, ...own, ...(st._forceLabels || []), ...auditCallouts].map(c => {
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
function crosses(a, b) {
  const side = (p, q, r) => (q.x - p.x) * (r.y - p.y) - (q.y - p.y) * (r.x - p.x);
  return side(a.from, a.to, b.from) * side(a.from, a.to, b.to) < 0 && side(b.from, b.to, a.from) * side(b.from, b.to, a.to) < 0;
}
function nearLine({from, to}, p) {
  const dx = to.x - from.x, dy = to.y - from.y, t = clamp(((p.x - from.x) * dx + (p.y - from.y) * dy) / (dx * dx + dy * dy || 1), 0, 1);
  return Math.hypot(from.x + dx * t - p.x, from.y + dy * t - p.y);
}
function placeCallouts() {
  if (!callouts.length || !area) return;
  const obstacles = [widgetBounds(gizmo), widgetBounds(document.getElementById("kittools"))].filter(Boolean);
  const meshes = viewFocus.shapes.map(id => {
    const obj = parts[id].obj;
    const bounds = screenBounds(partCorners(obj).map(p => p.clone().applyMatrix4(obj.matrixWorld)));
    return bounds && {...bounds, weight:viewFocus.primary.has(id) ? 1.3 : .48};
  }).filter(Boolean);
  // Only the red label belongs on a wrong-way ghost.
  const wrongWay = extras.filter(o => o.userData.ghost?.base).map(o => screenBounds(corners(new THREE.Box3().setFromObject(o)))).filter(Boolean);
  const views = [{area, obstacles, meshes, wrongWay, project:screenPoint, model:screenBounds(viewFocus.points) || area, own:callouts.filter(({c}) => !c.inset)},
    ...insets.map(inset => {
      const {left, top, right, bottom} = inset.area;
      const project = point => {
        const p = point.clone().project(inset.camera);
        return new THREE.Vector3(left + (p.x + 1) * (right - left) / 2, top + (1 - p.y) * (bottom - top) / 2, p.z);
      };
      const title = {left, right:left + 8 + (inset.text || "").length * 7, top, bottom:top + (inset.text ? 20 : 0)};
      return {area:inset.area, obstacles:[title], meshes:[], wrongWay:[], project, model:inset.area, own:callouts.filter(({c}) => c.inset === inset), tight:true};
    })];
  for (const view of views) placeLabels(view);
}
function placeLabels({area, obstacles, meshes, wrongWay, project, model, own, tight}) {
  const cx = (model.left + model.right) / 2, cy = (model.top + model.bottom) / 2;
  const wirePoints = extras.flatMap(obj => obj.userData.wirePoints || []).map(p => project(p)).filter(p => p.z >= -1 && p.z <= 1);
  const items = own.map(({c, label, leader}) => {
    const {x, y, z} = project(calloutPoint(c));
    const visible = z >= -1 && z <= 1 && x >= area.left && x <= area.right && y >= area.top && y <= area.bottom;
    leader.hidden = label.hidden = !visible;
    label.style.width = "max-content";
    label.style.maxWidth = `${Math.min(EMBED ? 166 : 205, (area.right - area.left) * .57)}px`;
    return {c, label, leader, x, y, visible};
  }).filter(item => item.visible);
  for (const item of items) Object.assign(item, {w:item.label.offsetWidth, h:item.label.offsetHeight});
  const pins = items.filter(item => item.c.color === "move"), free = items.filter(item => item.c.color !== "move");
  // One number serves neighbouring arrows of the same move. Two different numbers never cover each other.
  const fixed = [];
  for (const {c, label, leader, x, y, w, h} of pins) {
    leader.hidden = true;
    label.hidden = fixed.some(f => f.text === c.text && Math.hypot(f.x - x, f.y - y) < 70);
    if (label.hidden) continue;
    let spot;
    for (const [dx, dy] of [[0, 0], [1, 0], [-1, 0], [0, -1], [0, 1], [1, -1], [-1, -1], [1, 1], [-1, 1]]) {
      const left = clamp(x + dx * (w + 3) - w / 2, area.left, area.right - w), top = clamp(y + dy * (h + 3) - h / 2, area.top, area.bottom - h);
      spot = {left, top, right:left + w, bottom:top + h, x, y, text:c.text};
      if (!fixed.some(f => overlap(spot, f, 1))) break;
    }
    label.style.left = `${spot.left}px`;
    label.style.top = `${spot.top}px`;
    fixed.push(spot);
  }
  const arrange = order => {
    const placed = [...fixed], lines = [], result = [];
    let total = 0;
    for (const item of order) {
      const {c, x, y, w, h} = item, angle = Math.atan2(y - cy, x - cx);
      let best = null, bestScore = Infinity, bestLine;
      const tryPosition = (left, top, penalty) => {
        const r = {left, top, right:left + w, bottom:top + h};
        if ([...obstacles, ...placed].some(p => overlap(r, p, tight ? 2 : 5))) return;
        const line = {from:{x, y}, to:{x:clamp(x, r.left, r.right), y:clamp(y, r.top, r.bottom)}};
        if (wirePoints.some(p => p.x > r.left - 2 && p.x < r.right + 2 && p.y > r.top - 2 && p.y < r.bottom + 2)) penalty += 94;
        penalty += meshes.reduce((sum, b) => sum + Math.min(340, overlap(r, b) * b.weight / 4), 0);
        if (c.color !== "red" && wrongWay.some(b => overlap(r, b))) penalty += 340;
        // A leader that crosses another, or runs over another joint, points at the wrong thing.
        for (const other of lines) if (crosses(line, other)) penalty += 900;
        for (const other of items) {
          if (other === item || Math.hypot(other.x - x, other.y - y) < 3) continue;
          if (nearLine(line, other) < 7) penalty += 420;
          if (other.x > r.left - 5 && other.x < r.right + 5 && other.y > r.top - 5 && other.y < r.bottom + 5) penalty += 420;
        }
        for (const p of placed) if ([[p.left, p.top, p.right, p.bottom], [p.left, p.bottom, p.right, p.top]].some(([ax, ay, bx, by]) =>
          crosses(line, {from:{x:ax, y:ay}, to:{x:bx, y:by}}))) penalty += 500;
        if (x >= r.left - 3 && x <= r.right + 3 && y >= r.top - 3 && y <= r.bottom + 3) penalty += 240;
        if (penalty < bestScore) { best = r; bestScore = penalty; bestLine = line; }
      };
      const x0 = area.left + 4, y0 = area.top + 4, x1 = area.right - w - 4, y1 = area.bottom - h - 4;
      for (const radius of [13, 25, 42, 65, 95, 135]) for (const turn of [0, -.40, .40, -.82, .82, -1.35, 1.35, -2.1, 2.1, Math.PI]) {
        const left = clamp(x + Math.cos(angle + turn) * (radius + w / 2) - w / 2, x0, x1);
        const top = clamp(y + Math.sin(angle + turn) * (radius + h / 2) - h / 2, y0, y1);
        tryPosition(left, top, Math.hypot(left + w / 2 - x, top + h / 2 - y) * .53 + Math.abs(turn) * 9);
      }
      if (bestScore > 400) for (let top = y0; top <= y1; top += 8) for (let left = x0; left <= x1; left += 8) {
        tryPosition(left, top, Math.hypot(left + w / 2 - x, top + h / 2 - y) + (best ? 20 : 0));
      }
      if (best) { placed.push(best); lines.push(bestLine); }
      total += best ? bestScore : 5000;
      result.push({item, best});
    }
    return {total, result};
  };
  // Labels are placed one by one, so try a few orders and keep the clearest picture.
  const orders = [free, [...free].reverse(), [...free].sort((a, b) => a.x - b.x), [...free].sort((a, b) => b.x - a.x),
    [...free].sort((a, b) => a.y - b.y), [...free].sort((a, b) => b.y - a.y)];
  const {result} = (free.length > 1 ? orders : [free]).map(arrange).reduce((a, b) => b.total < a.total ? b : a);
  for (const {item:{leader, label, x, y}, best} of result) {
    leader.hidden = label.hidden = !best;
    if (!best) continue;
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
  const how = recipe.orientation || {};
  function download(data) {
    const url = URL.createObjectURL(new Blob([data], {type:"model/stl"}));
    const a = document.createElement("a");
    a.download = recipe.id + ".stl"; a.href = url; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  button.title = [how.print, how.supports && "Supports: " + how.supports].filter(Boolean).join(" ");
  if (recipe.print_stl_error) {
    button.disabled = true;
    button.title = recipe.print_stl_error;
  }
  button.onclick = () => {
    if (recipe.print_stl) {
      download(Uint8Array.from(atob(recipe.print_stl), c => c.charCodeAt(0)));
      return;
    }
    const group = recipeMesh(recipe, true), decals = [];
    group.traverse(o => { if (o.userData.decal) decals.push(o); });
    decals.forEach(o => o.removeFromParent());
    // Turn the recipe's print_up (model space, away from the bed) to STL +Z,
    // then rest the lowest point on Z = 0. Without one, model +Y is up.
    const up = new THREE.Vector3(...(recipe.orientation?.print_up || [0, 1, 0])).normalize();
    group.quaternion.setFromUnitVectors(up, new THREE.Vector3(0, 0, 1));
    group.updateMatrixWorld(true);
    const rest = new THREE.Box3().setFromObject(group, true); // vertex-exact for oblique print_up
    group.position.set(-(rest.min.x + rest.max.x) / 2, -(rest.min.y + rest.max.y) / 2, -rest.min.z);
    group.updateMatrixWorld(true);
    const data = new STLExporter().parse(group, {binary:true});
    download(data);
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
    if (a.reveal) setOpacity(a.obj, restOpacity(a.part) * Math.min(1, t * 1.45));
    if (t < 1) moving = true;
  }
  if (anim.length) {
    labelsDirty = true;
    scene.updateMatrixWorld(true);
    for (const update of movingExtras) update();
    if (!moving) {
      anim = [];
      for (const o of extras) if (o.userData.settled) o.visible = true;
      placeShadows();
    }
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
  for (const update of fitUpdates) update();
  updatePortUI();
  if (onKit) renderer.render(scene, kitCamera);
  else if (area) {
    renderer.clear();
    renderer.setScissor(area.left, frameHeight - area.bottom, area.right - area.left, area.bottom - area.top);
    renderer.setScissorTest(true);
    renderer.render(scene, camera);
    drawOutline();
    drawInsets();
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
