// Космический фон за лицом: туманность, три слоя звёзд, редкие падающие звёзды и маленький спутник на орбите.
import * as THREE from "three";
import { Winter } from "./winter.js";

const nebulaVertex = `
  varying vec2 vUv;
  void main() { vUv = uv; gl_Position = vec4(position.xy, 0.9999, 1.0); }`;

// Медленно текущие облака: фрактальный шум, два слоя цвета — синий и приглушённое золото.
const nebulaFragment = `
  uniform float uTime, uAspect, uLevel;
  uniform vec3 uCloudA, uCloudB;
  varying vec2 vUv;
  float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
  float noise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash(i), hash(i + vec2(1, 0)), u.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), u.x), u.y);
  }
  float fbm(vec2 p) {
    float v = 0.0, a = 0.5;
    for (int i = 0; i < 5; i++) { v += a * noise(p); p = p * 2.03 + vec2(1.7, 9.2); a *= 0.5; }
    return v;
  }
  void main() {
    vec2 p = vec2((vUv.x - 0.5) * uAspect, vUv.y - 0.5) * 2.4;
    float t = uTime * 0.012;
    vec2 q = vec2(fbm(p + vec2(t, -t * 0.6)), fbm(p + vec2(5.2, 1.3) - t * 0.4));
    float blue = smoothstep(0.48, 0.95, fbm(p + 1.6 * q + vec2(t * 0.5, 0.0)));
    float gold = smoothstep(0.6, 1.0, fbm(p * 1.3 + 2.1 * q + vec2(3.1, -t * 0.7)));
    // облака гуще по краям, у лица спокойнее
    float edge = smoothstep(0.15, 0.95, length(vec2((vUv.x - 0.5) * uAspect, vUv.y - 0.45)));
    vec3 c = uCloudA * blue * (0.4 + 0.6 * edge) + uCloudB * gold * edge;
    gl_FragColor = vec4(c * uLevel, 1.0);
  }`;

const starVertex = `
  attribute float size;
  attribute float seed;
  attribute vec3 color;
  uniform float uTime, uPixelRatio, uLevel;
  varying vec3 vColor;
  void main() {
    float twinkle = 0.65 + 0.35 * sin(uTime * (0.4 + seed * 2.2) + seed * 80.0);
    vColor = color * twinkle * uLevel * 2.2;
    gl_PointSize = size * uPixelRatio;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }`;

const starFragment = `
  varying vec3 vColor;
  void main() {
    float r = length(gl_PointCoord - 0.5);
    float a = smoothstep(0.5, 0.0, r);
    vec3 c = vColor * (a * a * 0.6 + smoothstep(0.18, 0.0, r) * 0.8);
    gl_FragColor = vec4(c, max(c.r, max(c.g, c.b)));
  }`;

const trailVertex = `
  attribute float fade;
  varying float vFade;
  void main() { vFade = fade; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`;

const trailFragment = `
  uniform vec3 uColor;
  uniform float uAlpha;
  varying float vFade;
  void main() {
    vec3 c = uColor * vFade * vFade * uAlpha;
    gl_FragColor = vec4(c, max(c.r, max(c.g, c.b)));
  }`;

// звёзды: три холодных оттенка и два акцентных (золотые или голубые — по облику)
const PALETTES = {
  gold: { stars: ["#C6CDE0", "#E6E9F2", "#8F9ABB", "#F3E3C3", "#E9C27A"], cloudA: [0.035, 0.05, 0.12], cloudB: [0.075, 0.048, 0.016] },
  blue: { stars: ["#C6CDE0", "#E6E9F2", "#8F9ABB", "#9FD8FF", "#4F9DFF"], cloudA: [0.03, 0.06, 0.15], cloudB: [0.02, 0.07, 0.12] },
};
// уровни яркости фона: выключен / тихий / обычный
export const SKY_LEVELS = { off: 0, quiet: 0.55, normal: 1 };

const ADDITIVE = { transparent: true, depthWrite: false, depthTest: false, blending: THREE.AdditiveBlending };

// Темы фона: космос или новогодняя зима (winter.js). ground — сцена лица: силуэты деревни рисуются в ней
// первыми, чтобы лицо было перед ними.
export class Sky {
  constructor(scene, pixelRatio, palette = "gold", ground = null) {
    this.scene = scene;
    this.ground = ground || scene;
    this.overlay = new THREE.Scene(); // огоньки поверх всего (отдельный проход в конце)
    this.pixelRatio = pixelRatio;
    this.theme = "space";
    this.winter = null;
    this.aspect = 1;
    this.height = 800;
    const pal = PALETTES[palette] || PALETTES.gold;
    const STAR_COLORS = pal.stars.map((c) => new THREE.Color(c));
    this.level = SKY_LEVELS.normal;
    this.shown = this.level;
    this.root = new THREE.Group();
    scene.add(this.root);

    this.nebulaUniforms = { uTime: { value: 0 }, uAspect: { value: 1 }, uLevel: { value: 1 },
      uCloudA: { value: new THREE.Vector3(...pal.cloudA) }, uCloudB: { value: new THREE.Vector3(...pal.cloudB) } };
    this.nebula = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), new THREE.ShaderMaterial({
      uniforms: this.nebulaUniforms, vertexShader: nebulaVertex, fragmentShader: nebulaFragment, ...ADDITIVE }));
    this.nebula.frustumCulled = false;
    this.nebula.renderOrder = -10;
    this.root.add(this.nebula);

    // Три слоя: дальние — мелкие и тусклые, ближние — крупнее; при движении головы сдвигаются по-разному
    this.starUniforms = { uTime: { value: 0 }, uPixelRatio: { value: pixelRatio }, uLevel: { value: 1 } };
    const starMat = new THREE.ShaderMaterial({
      uniforms: this.starUniforms, vertexShader: starVertex, fragmentShader: starFragment, ...ADDITIVE });
    this.layers = [
      { n: 650, z: -170, size: [2.0, 3.4], bright: [0.35, 0.8], parallax: 0.12, drift: 0.0006 },
      { n: 320, z: -110, size: [2.6, 4.4], bright: [0.45, 1.0], parallax: 0.25, drift: 0.001 },
      { n: 90, z: -65, size: [3.2, 6.0], bright: [0.6, 1.2], parallax: 0.45, drift: 0.0016 },
    ].map((layer) => {
      const half = (62 - layer.z) * Math.tan(THREE.MathUtils.degToRad(15)) * 1.35;
      const pos = new Float32Array(layer.n * 3), col = new Float32Array(layer.n * 3);
      const size = new Float32Array(layer.n), seed = new Float32Array(layer.n);
      for (let i = 0; i < layer.n; i++) {
        pos.set([(Math.random() - 0.5) * half * 2 * 2.0, (Math.random() - 0.5) * half * 2, layer.z + (Math.random() - 0.5) * 20], i * 3);
        const c = STAR_COLORS[Math.random() < 0.82 ? Math.floor(Math.random() * 3) : 3 + Math.floor(Math.random() * 2)];
        const b = layer.bright[0] + Math.pow(Math.random(), 2.5) * (layer.bright[1] - layer.bright[0]);
        col.set([c.r * b, c.g * b, c.b * b], i * 3);
        size[i] = layer.size[0] + Math.pow(Math.random(), 3) * (layer.size[1] - layer.size[0]);
        seed[i] = Math.random();
      }
      const g = new THREE.BufferGeometry();
      g.setAttribute("position", new THREE.BufferAttribute(pos, 3));
      g.setAttribute("color", new THREE.BufferAttribute(col, 3));
      g.setAttribute("size", new THREE.BufferAttribute(size, 1));
      g.setAttribute("seed", new THREE.BufferAttribute(seed, 1));
      const points = new THREE.Points(g, starMat);
      points.renderOrder = -9;
      points.frustumCulled = false;
      this.root.add(points);
      return { ...layer, points };
    });

    this.meteor = this.makeTrail(28, new THREE.Color("#F3E3C3"));
    this.meteor.next = 25 + Math.random() * 40;
    this.meteor.life = -1;

    this.satellite = this.makeSatellite();
    this.satellite.next = 40 + Math.random() * 60;
    this.satellite.life = -1;
  }

  makeTrail(n, color) {
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(new Float32Array(n * 3), 3));
    g.setAttribute("fade", new THREE.BufferAttribute(Float32Array.from({ length: n }, (_, i) => i / (n - 1)), 1));
    const u = { uColor: { value: color }, uAlpha: { value: 0 } };
    const line = new THREE.Line(g, new THREE.ShaderMaterial({ uniforms: u, vertexShader: trailVertex, fragmentShader: trailFragment, ...ADDITIVE }));
    line.frustumCulled = false;
    line.renderOrder = -8;
    this.root.add(line);
    return { line, n, u };
  }

  // Спутник-1 в миниатюре: светящийся шарик с четырьмя усами-антеннами и бледный след орбиты
  makeSatellite() {
    const body = new THREE.Group();
    const halo = document.createElement("canvas");
    halo.width = halo.height = 64;
    const g = halo.getContext("2d");
    const grad = g.createRadialGradient(32, 32, 0, 32, 32, 32);
    [[0, "#fff6dc"], [0.18, "#f3d69a"], [0.4, "#4a3612"], [1, "#000"]].forEach(([o, c]) => grad.addColorStop(o, c));
    g.fillStyle = grad;
    g.fillRect(0, 0, 64, 64);
    const tex = new THREE.CanvasTexture(halo);
    tex.colorSpace = THREE.SRGBColorSpace;
    const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, ...ADDITIVE }));
    sprite.scale.set(2.6, 2.6, 1);
    const ant = new THREE.BufferGeometry();
    const a = [];
    for (const [y, z] of [[0.18, 0.12], [-0.18, 0.12], [0.18, -0.12], [-0.18, -0.12]]) a.push(0, 0, 0, -1.9, y * 3.2, z * 3.2);
    ant.setAttribute("position", new THREE.Float32BufferAttribute(a, 3));
    const antennas = new THREE.LineSegments(ant, new THREE.LineBasicMaterial({ color: "#E9C27A", ...ADDITIVE }));
    body.add(sprite, antennas);
    body.renderOrder = 5;
    this.root.add(body);
    const trail = this.makeTrail(40, new THREE.Color("#C9973B"));
    return { body, sprite, antennas, trail, history: [] };
  }

  setLevel(name) { this.level = SKY_LEVELS[name] ?? SKY_LEVELS.normal; }

  // space | winter; новогодний фон создаётся при первом включении
  setTheme(name) {
    this.theme = name === "winter" ? "winter" : "space";
    if (this.theme === "winter" && !this.winter) {
      this.winter = new Winter(this.scene, this.ground, this.pixelRatio, this.overlay);
      this.winter.resize(this.aspect, this.height);
    }
  }

  resize(aspect, height = this.height) {
    this.aspect = aspect;
    this.height = height;
    this.nebulaUniforms.uAspect.value = aspect;
    this.winter?.resize(aspect, height);
  }

  update(t, dt, head) {
    this.shown += (this.level - this.shown) * (1 - Math.exp(-2 * dt));
    const level = this.shown;
    const winter = this.theme === "winter";
    this.winter?.setVisible(winter && level > 0.01);
    if (winter && level > 0.01) this.winter.update(t, dt, head, level);
    this.root.visible = !winter && level > 0.01;
    if (!this.root.visible) return;
    this.nebulaUniforms.uTime.value = t;
    this.nebulaUniforms.uLevel.value = level;
    this.starUniforms.uTime.value = t;
    this.starUniforms.uLevel.value = level;
    for (const l of this.layers) {
      l.points.rotation.y = head.rotation.y * l.parallax;
      l.points.rotation.x = head.rotation.x * l.parallax;
      l.points.rotation.z = t * l.drift;
    }
    this.updateMeteor(t, dt, level);
    this.updateSatellite(t, dt, level);
  }

  updateMeteor(t, dt, level) {
    const m = this.meteor;
    if (m.life < 0) {
      m.u.uAlpha.value = 0;
      if (t < m.next) return;
      // старт вверху сбоку от головы, полёт вниз и наружу — лицо не пересекает
      const side = Math.random() < 0.5 ? -1 : 1;
      m.from = new THREE.Vector3(side * (22 + Math.random() * 25), 20 + Math.random() * 16, -90);
      m.dir = new THREE.Vector3(side * (0.75 + Math.random() * 0.4), -0.45 - Math.random() * 0.3, 0).normalize();
      m.speed = 70 + Math.random() * 40;
      m.duration = 0.9 + Math.random() * 0.6;
      m.life = m.skip || 0;
    }
    m.life += dt;
    const p = m.life / m.duration;
    if (p >= 1) { m.life = -1; m.next = t + 60 + Math.random() * 90; return; }
    const head = m.from.clone().addScaledVector(m.dir, m.speed * m.life);
    const tail = Math.min(m.life, 0.35) * m.speed;
    const pos = m.line.geometry.attributes.position;
    for (let i = 0; i < m.n; i++) {
      const k = 1 - i / (m.n - 1);
      pos.setXYZ(i, head.x - m.dir.x * tail * k, head.y - m.dir.y * tail * k, head.z);
    }
    pos.needsUpdate = true;
    m.u.uAlpha.value = Math.sin(p * Math.PI) * 0.9 * level;
  }

  updateSatellite(t, dt, level) {
    const s = this.satellite;
    if (s.life < 0) {
      s.body.visible = false;
      s.trail.u.uAlpha.value = 0;
      if (t < s.next) return;
      s.life = s.skip || 0;
      s.duration = this.satDuration || 32; // ролик просит пролёт побыстрее
      s.history = [];
      s.incline = (Math.random() - 0.5) * 0.4;
      s.dir = Math.random() < 0.5 ? 1 : -1;
    }
    s.life += dt;
    const p = s.life / s.duration;
    if (p >= 1) { s.life = -1; s.next = t + 150 + Math.random() * 150; return; }
    // дальняя половина наклонной орбиты: выходит сбоку, проходит за головой (там гаснет) и уходит в другую сторону
    const ang = s.dir * (-Math.PI * 0.6 + p * Math.PI * 1.2);
    const r = 31;
    const x = Math.sin(ang) * r, z = -Math.cos(ang) * r * 0.6 - 8;
    const y = 3 + x * s.incline;
    const prev = s.body.position.clone();
    s.body.position.set(x, y, z);
    if (s.life > dt) {
      const v = s.body.position.clone().sub(prev);
      s.body.rotation.z = Math.atan2(v.y, v.x); // антенны тянутся назад по ходу движения
    }
    const hidden = 1 - THREE.MathUtils.smoothstep(Math.abs(x), 11, 17); // за силуэтом головы
    const alpha = Math.min(1, p * 5, (1 - p) * 5) * (1 - 0.9 * hidden) * level;
    s.body.visible = true;
    s.sprite.material.opacity = alpha;
    s.antennas.material.opacity = alpha * 0.8;
    s.history.unshift(s.body.position.clone());
    s.history.length = Math.min(s.history.length, 70);
    const pos = s.trail.line.geometry.attributes.position;
    for (let i = 0; i < s.trail.n; i++) {
      const h = s.history[Math.min(s.history.length - 1, Math.floor(i / (s.trail.n - 1) * (s.history.length - 1)))];
      pos.setXYZ(s.trail.n - 1 - i, h.x, h.y, h.z);
    }
    pos.needsUpdate = true;
    s.trail.u.uAlpha.value = alpha * 0.35;
  }

  // для проверки: запустить падающую звезду или пролёт спутника в момент t (секунды от старта)
  // (отрицательное t — начать так, будто пролёт идёт уже |t| секунд)
  trigger(what, t) {
    const o = what === "meteor" ? this.meteor : this.satellite;
    o.next = Math.max(t, 0);
    o.skip = Math.max(-t, 0);
  }
}
