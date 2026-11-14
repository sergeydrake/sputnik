// Облик «Снежный шар»: стеклянная сфера на деревянной подставке с золотыми кольцами, внутри — сугроб,
// ёлочка и изба с тёплым окном. Снег внутри живой: пока Спутник говорит, снежинки взлетают от голоса,
// в тишине оседают на дно, когда думает — кружатся по спирали. Глаза, рот, эмоции — как у «Планеты» (orb.js).
import * as THREE from "three";
import { OrbFace } from "./orb.js";

const R = 11; // радиус шара — как у «Планеты»: глаза и рот стоят на его поверхности
const INNER = R * 0.9; // снег не выходит за стекло
const FLOOR_Y = -6.3; // верх сугроба внутри

const glassVertex = `
  varying vec3 vN, vV;
  void main() {
    vec4 mv = modelViewMatrix * vec4(position, 1.0);
    vN = normalize(normalMatrix * normal);
    vV = normalize(-mv.xyz);
    gl_Position = projectionMatrix * mv;
  }`;

// Стекло: светлый край (Френель) и лёгкая голубизна; середина почти прозрачная, чтобы лицо читалось
const glassFragment = `
  uniform float uAlpha;
  varying vec3 vN, vV;
  void main() {
    float f = pow(1.0 - abs(dot(vN, vV)), 2.6);
    vec3 c = vec3(0.55, 0.72, 1.0) * (0.012 + 0.5 * f) * uAlpha;
    gl_FragColor = vec4(c, 1.0);
  }`;

const flakeVertex = `
  attribute float seed;
  attribute float rest;
  uniform float uPixelRatio, uTime, uSparkle, uAlpha;
  varying float vAlpha;
  varying float vGold;
  void main() {
    vec4 mv = modelViewMatrix * vec4(position, 1.0);
    float tw = 0.75 + 0.25 * sin(uTime * (1.5 + seed * 3.0) + seed * 50.0);
    float spark = uSparkle * pow(max(0.0, sin(uTime * (4.0 + seed * 6.0) + seed * 90.0)), 8.0);
    vAlpha = (mix(0.85, 0.45, rest) * tw + spark * 1.5) * uAlpha;
    vGold = spark;
    gl_PointSize = (2.2 + 2.6 * seed + spark * 3.0) * uPixelRatio * (62.0 / -mv.z);
    gl_Position = projectionMatrix * mv;
  }`;

const flakeFragment = `
  varying float vAlpha;
  varying float vGold;
  void main() {
    float r = length(gl_PointCoord - 0.5);
    float a = smoothstep(0.5, 0.05, r) * vAlpha;
    vec3 c = mix(vec3(0.9, 0.95, 1.0), vec3(1.0, 0.85, 0.5), min(1.0, vGold));
    gl_FragColor = vec4(c * a, a);
  }`;

function canvasTex(size, draw) {
  const c = document.createElement("canvas");
  c.width = c.height = size;
  const g = c.getContext("2d");
  draw(g, size);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

export class SnowGlobeFace extends OrbFace {
  constructor(canvas, head, opts = {}) {
    super(canvas, head, opts);
    this.ball.visible = this.ring.visible = this.core.visible = false; // тело «Планеты» не нужно
    this.bloom.strength = 0.5;
    this.bloom.threshold = 0.72; // светятся глаза и окно избы, а не снег и стекло
    const additive = { transparent: true, depthWrite: false, depthTest: false, blending: THREE.AdditiveBlending };

    // свет для подставки и сценки внутри: лунный сверху и тёплый от окна избы
    this.scene.add(new THREE.HemisphereLight("#AFC4F0", "#2A2238", 0.8));
    const moon = new THREE.DirectionalLight("#E6EEFF", 0.9);
    moon.position.set(-20, 30, 40);
    this.scene.add(moon);
    const warm = new THREE.PointLight("#FFB060", 30, 30, 2);
    warm.position.set(6, -5, 4);
    this.group.add(warm);

    this.body = new THREE.Group();
    this.group.add(this.body);

    // подставка: тёмное дерево, золотые кольца сверху и снизу
    const wood = new THREE.MeshStandardMaterial({ color: "#7A4A26", roughness: 0.55, metalness: 0.05 });
    const gold = new THREE.MeshStandardMaterial({ color: "#D9A548", roughness: 0.3, metalness: 0.9, emissive: "#3A2608" });
    const stand = new THREE.Mesh(new THREE.CylinderGeometry(6.6, 8.6, 3.8, 64), wood);
    stand.position.y = -10.9;
    const plinth = new THREE.Mesh(new THREE.CylinderGeometry(8.9, 9.2, 0.9, 64), wood);
    plinth.position.y = -13.2;
    const ringTop = new THREE.Mesh(new THREE.TorusGeometry(6.65, 0.32, 12, 64), gold);
    ringTop.rotation.x = Math.PI / 2;
    ringTop.position.y = -9.05;
    const ringLow = new THREE.Mesh(new THREE.TorusGeometry(8.75, 0.28, 12, 64), gold);
    ringLow.rotation.x = Math.PI / 2;
    ringLow.position.y = -12.75;
    this.body.add(stand, plinth, ringTop, ringLow);

    // сценка внутри: сугроб, ёлочка со звёздочкой, изба с окном (всё за лицом, в задней половине шара)
    const snowMat = new THREE.MeshStandardMaterial({ color: "#B9C6DD", roughness: 1 });
    const mound = new THREE.Mesh(new THREE.SphereGeometry(1, 48, 24), snowMat);
    mound.scale.set(6.8, 2.4, 6.8);
    mound.position.y = FLOOR_Y - 2.3;
    this.body.add(mound);
    const needles = new THREE.MeshStandardMaterial({ color: "#1F5A3A", roughness: 0.8 });
    const fir = new THREE.Group();
    [[1.7, 1.6, 0], [1.35, 1.4, 1.0], [0.95, 1.2, 1.9]].forEach(([r, h, y]) => {
      const cone = new THREE.Mesh(new THREE.ConeGeometry(r, h, 20), needles);
      cone.position.y = y + h / 2;
      fir.add(cone);
    });
    const firStar = new THREE.Mesh(new THREE.OctahedronGeometry(0.32), gold);
    firStar.position.y = 3.35;
    fir.add(firStar);
    fir.position.set(-4.4, FLOOR_Y - 0.4, -2.6);
    fir.scale.setScalar(0.8);
    this.body.add(fir);
    const izba = new THREE.Group();
    const logs = new THREE.MeshStandardMaterial({ color: "#6B4228", roughness: 0.8 });
    const box = new THREE.Mesh(new THREE.BoxGeometry(2.6, 1.6, 1.8), logs);
    box.position.y = 0.8;
    const gable = new THREE.Shape([new THREE.Vector2(-1.65, 0), new THREE.Vector2(1.65, 0), new THREE.Vector2(0, 1.5)]);
    const roof = new THREE.Mesh(new THREE.ExtrudeGeometry(gable, { depth: 2.2, bevelEnabled: false }), snowMat); // крыша под снегом
    roof.position.set(0, 1.6, -1.1);
    const glowWin = new THREE.Mesh(new THREE.PlaneGeometry(0.6, 0.6), new THREE.MeshBasicMaterial({ color: "#FFC070" }));
    glowWin.position.set(0, 0.85, 0.91);
    izba.add(box, roof, glowWin);
    izba.position.set(4.3, FLOOR_Y - 0.4, -2.6);
    izba.scale.setScalar(0.72);
    izba.rotation.y = -0.35;
    this.body.add(izba);

    // стекло и блик
    this.glassU = { uAlpha: { value: 0 } };
    this.glass = new THREE.Mesh(new THREE.SphereGeometry(R, 64, 48), new THREE.ShaderMaterial({
      uniforms: this.glassU, vertexShader: glassVertex, fragmentShader: glassFragment, ...additive }));
    this.glass.renderOrder = 3;
    this.body.add(this.glass);
    const shine = canvasTex(128, (g, s) => {
      g.strokeStyle = "rgba(255,255,255,0.9)"; g.lineCap = "round";
      g.shadowColor = "#fff"; g.shadowBlur = 8;
      g.lineWidth = s * 0.045; g.beginPath(); g.arc(s / 2, s / 2, s * 0.4, Math.PI * 1.08, Math.PI * 1.42); g.stroke();
      g.lineWidth = s * 0.025; g.beginPath(); g.arc(s / 2, s / 2, s * 0.4, Math.PI * 1.5, Math.PI * 1.56); g.stroke();
    });
    this.shine = new THREE.Sprite(new THREE.SpriteMaterial({ map: shine, ...additive }));
    this.shine.scale.set(R * 2.05, R * 2.05, 1);
    this.shine.position.z = 1;
    this.shine.renderOrder = 6;
    this.body.add(this.shine);

    // снег внутри шара
    const n = 420;
    this.flakes = { n, p: new Float32Array(n * 3), v: new Float32Array(n * 3), rest: new Float32Array(n) };
    for (let i = 0; i < n; i++) {
      const a = Math.random() * Math.PI * 2, r = Math.sqrt(Math.random()) * 6.2;
      const settled = Math.random() < 0.7;
      const x = Math.cos(a) * r, z = Math.sin(a) * r;
      const y = settled ? this.floor(x, z) : FLOOR_Y + Math.random() * (INNER - FLOOR_Y);
      this.flakes.p.set([x, y, z], i * 3);
      this.flakes.rest[i] = settled ? 1 : 0;
    }
    const fg = new THREE.BufferGeometry();
    fg.setAttribute("position", new THREE.BufferAttribute(this.flakes.p, 3).setUsage(THREE.DynamicDrawUsage));
    fg.setAttribute("rest", new THREE.BufferAttribute(this.flakes.rest, 1).setUsage(THREE.DynamicDrawUsage));
    fg.setAttribute("seed", new THREE.BufferAttribute(Float32Array.from({ length: n }, () => Math.random()), 1));
    this.flakeU = { uPixelRatio: { value: this.renderer.getPixelRatio() }, uTime: { value: 0 }, uSparkle: { value: 0 }, uAlpha: { value: 0 } };
    this.snow = new THREE.Points(fg, new THREE.ShaderMaterial({
      uniforms: this.flakeU, vertexShader: flakeVertex, fragmentShader: flakeFragment, ...additive }));
    this.snow.renderOrder = 4;
    this.snow.frustumCulled = false;
    this.body.add(this.snow);

    for (const e of this.eyes) e.pill.renderOrder = e.arc.renderOrder = 5;
    this.mouthLine.renderOrder = this.mouthGlow.renderOrder = 5;
    this.stir = 0;
    this.lastEmotion = "нейтрально";
    this.shudder = 0;
  }

  // поверхность сугроба под точкой (x, z) — снежинки ложатся на неё
  floor(x, z) {
    const k = 1 - (x * x + z * z) / 46;
    return k > 0 ? FLOOR_Y - 2.3 + 2.4 * Math.sqrt(k) : -R;
  }

  update(t, dt, { ease, glow, mouth, spin }) {
    this.body.scale.setScalar(Math.max(0.001, ease));
    this.glassU.uAlpha.value = ease * (0.75 + 0.25 * glow);
    this.shine.material.opacity = 0.16 * ease;
    this.flakeU.uAlpha.value = ease;
    this.flakeU.uTime.value = t;

    const emotion = t < this.emotionUntil ? this.emotion : "нейтрально";
    if (emotion !== this.lastEmotion && emotion === "удивление") this.shudder = 0.45;
    this.lastEmotion = emotion;
    this.flakeU.uSparkle.value += ((emotion === "радость" ? 1 : 0) - this.flakeU.uSparkle.value) * (1 - Math.exp(-3 * dt));
    // удивление — шар вздрагивает и снег подлетает
    if (this.shudder > 0) {
      this.shudder -= dt;
      this.body.position.x = Math.sin(t * 70) * 0.25 * this.shudder;
      this.stir = Math.max(this.stir, 0.6);
    } else this.body.position.x = 0;

    // голос поднимает снег: чем громче (шире рот), тем чаще и выше взлетают снежинки
    this.stir += (mouth.open - this.stir) * (1 - Math.exp(-(mouth.open > this.stir ? 10 : 2) * dt));
    const fall = emotion === "грусть" ? 0.35 : 0.8; // грусть — снег падает медленно
    const f = this.flakes;
    for (let i = 0; i < f.n; i++) {
      const j = i * 3;
      let x = f.p[j], y = f.p[j + 1], z = f.p[j + 2];
      let vx = f.v[j], vy = f.v[j + 1], vz = f.v[j + 2];
      const kick = Math.random() < this.stir * dt * 2.2;
      if (f.rest[i] && !kick && spin < 0.2) continue;
      if (kick) {
        vy = 3 + Math.random() * 6 * (0.5 + this.stir);
        vx += (Math.random() - 0.5) * 3;
        vz += (Math.random() - 0.5) * 3;
        f.rest[i] = 0;
      }
      // думает — кружится по спирали вокруг вертикали и не оседает
      if (spin > 0.05) {
        const r = Math.hypot(x, z) + 0.5;
        vx += (-z / r * 5 - x * 0.25) * spin * dt * 3;
        vz += (x / r * 5 - z * 0.25) * spin * dt * 3;
        vy += ((FLOOR_Y + 6 + Math.sin(t + i) * 4) - y) * spin * dt * 0.8;
        f.rest[i] = 0;
      }
      // вода в шаре: сильное сопротивление, к медленному падению
      const drag = 1 - Math.exp(-1.6 * dt);
      vx += (0 - vx) * drag;
      vz += (0 - vz) * drag;
      vy += (-fall - vy) * drag;
      vx += Math.sin(t * 0.7 + i) * 0.15 * dt;
      x += vx * dt; y += vy * dt; z += vz * dt;
      const d = Math.hypot(x, y, z);
      if (d > INNER) { // о стекло
        const k = INNER / d;
        x *= k; y *= k; z *= k;
        const dot = (vx * x + vy * y + vz * z) / (INNER * INNER);
        vx -= 1.6 * dot * x; vy -= 1.6 * dot * y; vz -= 1.6 * dot * z;
      }
      const fl = this.floor(x, z);
      if (y < fl && vy <= 0) { // легла на сугроб
        y = fl; vx = vy = vz = 0;
        if (spin < 0.05) f.rest[i] = 1;
      }
      f.p[j] = x; f.p[j + 1] = y; f.p[j + 2] = z;
      f.v[j] = vx; f.v[j + 1] = vy; f.v[j + 2] = vz;
    }
    this.snow.geometry.attributes.position.needsUpdate = true;
    this.snow.geometry.attributes.rest.needsUpdate = true;
  }
}
