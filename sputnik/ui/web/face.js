// Лицо Спутника: облако точек и сетка (Three.js), мимика — смешивание морфов из head.json.
import * as THREE from "three";
import { EffectComposer } from "./vendor/jsm/postprocessing/EffectComposer.js";
import { RenderPass } from "./vendor/jsm/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "./vendor/jsm/postprocessing/UnrealBloomPass.js";
import { OutputPass } from "./vendor/jsm/postprocessing/OutputPass.js";
import { Sky } from "./sky.js";
import { MASK_BACKGROUND, MaskSkin } from "./mask.js";

const GOLD = new THREE.Color("#C9973B");
const GOLD_LIGHT = new THREE.Color("#E9C27A");
const MIST = new THREE.Color("#8F9ABB");
const BACKGROUND = new THREE.Color("#0D1730");

// Выражения лица: веса морфов, наклон головы, направление взгляда и холодность цвета.
export const EMOTIONS = {
  "нейтрально": { morphs: {} },
  "радость": { morphs: { smileL: 0.75, smileR: 0.75, squintL: 0.35, squintR: 0.35, browUpL: 0.15, browUpR: 0.15 }, glow: 1.15 },
  "ирония": { morphs: { smileL: 0.5, smileR: 0.08, browUpR: 0.6, squintL: 0.25 }, tilt: 0.05 },
  "удивление": { morphs: { browUpL: 0.95, browUpR: 0.95, eyeWideL: 0.9, eyeWideR: 0.9, jawOpen: 0.12 }, glow: 1.15 },
  "грусть": { morphs: { browInnerUp: 0.85, frown: 0.6, squintL: 0.1, squintR: 0.1 }, pitch: 0.07, cool: 0.55, glow: 0.85, gaze: [0, -0.25] },
  "задумчивость": { morphs: { browDownL: 0.35, browUpR: 0.3, frown: 0.12 }, tilt: -0.05, gaze: [-0.35, 0.3] },
  "сочувствие": { morphs: { browInnerUp: 0.6, smileL: 0.18, smileR: 0.18 }, tilt: 0.07, pitch: 0.03, cool: 0.25 },
  "серьёзность": { morphs: { browDownL: 0.4, browDownR: 0.4, squintL: 0.2, squintR: 0.2 }, pitch: -0.02 },
};

// Состояния ассистента: общая яркость, наклон «внимания», сканирующая полоса.
const STATES = {
  loading: { glow: 0.45, scan: 1 },
  idle: { glow: 0.7 },
  dialog: { glow: 0.95 },
  listening: { glow: 1.2, lean: -0.05 },
  thinking: { glow: 1.0, scan: 1 },
  speaking: { glow: 1.08 },
  muted: { glow: 0.45 },
  saving: { glow: 0.5, scan: 1 },
};

const pointVertex = `
  attribute float brightness;
  attribute float seed;
  uniform float uTime, uSize, uPixelRatio, uGlow, uScanY, uScan, uAssemble;
  varying float vAlpha;
  varying float vSeed;
  void main() {
    vec4 mv = modelViewMatrix * vec4(position, 1.0);
    float twinkle = 0.7 + 0.3 * sin(uTime * (0.6 + seed * 1.8) + seed * 50.0);
    float front = smoothstep(-13.0, 7.0, position.z);
    float scan = uScan * exp(-pow((position.y - uScanY) / 1.4, 2.0)) * 1.6;
    vAlpha = brightness * twinkle * (0.3 + 0.7 * front) * uGlow * (1.0 + scan) * uAssemble;
    vSeed = seed;
    gl_PointSize = uSize * uPixelRatio * (0.55 + 0.55 * brightness) * (70.0 / -mv.z);
    gl_Position = projectionMatrix * mv;
  }`;

const pointFragment = `
  uniform vec3 uColorA, uColorB;
  uniform float uCool;
  varying float vAlpha;
  varying float vSeed;
  void main() {
    float r = length(gl_PointCoord - 0.5);
    float a = smoothstep(0.5, 0.0, r);
    a = a * a * 0.7 + smoothstep(0.14, 0.0, r) * 0.6;
    vec3 col = mix(uColorA, uColorB, clamp(vSeed * 0.5 + uCool, 0.0, 1.0));
    vec3 c = col * a * vAlpha;
    gl_FragColor = vec4(c, max(c.r, max(c.g, c.b)));
  }`;

const lineVertex = `
  attribute float brightness;
  uniform float uGlow, uScanY, uScan, uAssemble;
  varying float vAlpha;
  void main() {
    float front = smoothstep(-13.0, 7.0, position.z);
    float scan = uScan * exp(-pow((position.y - uScanY) / 1.4, 2.0)) * 2.0;
    vAlpha = min(brightness, 1.0) * (0.2 + 0.8 * front) * uGlow * (1.0 + scan) * uAssemble;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }`;

const lineFragment = `
  uniform vec3 uColor;
  uniform float uAlpha;
  varying float vAlpha;
  void main() {
    vec3 c = uColor * vAlpha * uAlpha;
    gl_FragColor = vec4(c, max(c.r, max(c.g, c.b)));
  }`;

function glowTexture(ring) {
  // яркость в цвете на чёрном, без прозрачности: при сложении цветов края спрайта не видны
  const s = 128, c = document.createElement("canvas");
  c.width = c.height = s;
  const g = c.getContext("2d");
  g.fillStyle = "#000";
  g.fillRect(0, 0, s, s);
  const grad = g.createRadialGradient(s / 2, s / 2, 0, s / 2, s / 2, s / 2);
  const stops = ring
    ? [[0, "#fff8e6"], [0.1, "#ffe9b8"], [0.2, "#3a2a10"], [0.33, "#e9c27a"], [0.45, "#5a3f14"], [0.7, "#120c04"], [1, "#000"]]
    : [[0, "#6b5428"], [0.35, "#2a1d08"], [1, "#000"]];
  for (const [o, col] of stops) grad.addColorStop(o, col);
  g.fillStyle = grad;
  g.fillRect(0, 0, s, s);
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

const damp = (cur, target, rate, dt) => cur + (target - cur) * (1 - Math.exp(-rate * dt));

export class Face {
  // opts.manual — покадровый режим для видео: время задаёт вызывающий (frame(dt)), размер — opts.width×opts.height
  constructor(canvas, head, opts = {}) {
    this.head = head;
    this.opts = opts;
    this.look = opts.look === "mask" ? "mask" : "classic"; // облик: золотая сетка или синяя маска
    this.vnow = 0; // «часы» ручного режима, мс
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: "low-power", preserveDrawingBuffer: !!opts.manual });
    // фон очищается в выходном пространстве цветов, а OutputPass кодирует sRGB ещё раз — передаём линейные значения
    const bg = this.look === "mask" ? MASK_BACKGROUND : BACKGROUND;
    this.renderer.setClearColor(new THREE.Color().setRGB(bg.r, bg.g, bg.b, THREE.SRGBColorSpace));
    this.renderer.setPixelRatio(opts.manual ? 1 : Math.min(window.devicePixelRatio, 2));
    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(30, 1, 1, 400);
    this.camera.position.set(0, -2, 62);
    this.composer = new EffectComposer(this.renderer);
    this.composer.addPass(new RenderPass(this.scene, this.camera));
    this.bloom = new UnrealBloomPass(new THREE.Vector2(256, 256), 1.0, 0.4, 0.22);
    if (!location.search.includes("nobloom")) this.composer.addPass(this.bloom);
    // фон — отдельной сценой после свечения: на мелких звёздах bloom даёт квадратные ореолы
    this.skyScene = new THREE.Scene();
    this.sky = new Sky(this.skyScene, this.renderer.getPixelRatio(), this.look === "mask" ? "blue" : "gold", this.scene);
    const skyPass = new RenderPass(this.skyScene, this.camera);
    skyPass.clear = false;
    this.composer.addPass(skyPass);
    // поверх всего — огоньки фона (гирлянды, звезда на ёлке): у обликов, где небо рисуется первым, они иначе
    // оказались бы под силуэтами деревни
    const overlayPass = new RenderPass(this.sky.overlay, this.camera);
    overlayPass.clear = false;
    this.composer.addPass(overlayPass);
    this.composer.addPass(new OutputPass());
    this.group = new THREE.Group();
    this.scene.add(this.group);

    const n = head.count;
    this.base = Float32Array.from(head.positions);
    this.pos = new Float32Array(this.base);
    this.scatter = new Float32Array(n * 3);
    for (let i = 0; i < n * 3; i++) this.scatter[i] = this.base[i] * (1.6 + Math.random() * 1.4) + (Math.random() - 0.5) * 30;
    this.morphNames = Object.keys(head.morphs);
    this.morphs = Object.fromEntries(this.morphNames.map((k) => [k, Float32Array.from(head.morphs[k])]));

    const geom = new THREE.BufferGeometry();
    this.posAttr = new THREE.BufferAttribute(this.pos, 3);
    this.posAttr.setUsage(THREE.DynamicDrawUsage);
    geom.setAttribute("position", this.posAttr);
    geom.setAttribute("brightness", new THREE.BufferAttribute(Float32Array.from(head.brightness), 1));
    const seeds = new Float32Array(n).map(() => Math.random());
    geom.setAttribute("seed", new THREE.BufferAttribute(seeds, 1));

    this.uniforms = {
      uTime: { value: 0 }, uSize: { value: 5.2 }, uPixelRatio: { value: this.renderer.getPixelRatio() },
      uGlow: { value: 0.5 }, uScanY: { value: 0 }, uScan: { value: 0 }, uAssemble: { value: 0 },
      uColorA: { value: GOLD_LIGHT }, uColorB: { value: MIST }, uCool: { value: 0 },
    };
    const additive = { transparent: true, depthWrite: false, depthTest: false, blending: THREE.AdditiveBlending };
    this.points = new THREE.Points(geom, new THREE.ShaderMaterial({
      uniforms: this.uniforms, vertexShader: pointVertex, fragmentShader: pointFragment, ...additive }));

    const lines = (edges, color, alpha) => {
      const g = new THREE.BufferGeometry();
      g.setAttribute("position", this.posAttr);
      g.setAttribute("brightness", geom.getAttribute("brightness"));
      g.setIndex(edges);
      const u = { ...this.uniforms, uColor: { value: color }, uAlpha: { value: alpha } };
      return new THREE.LineSegments(g, new THREE.ShaderMaterial({
        uniforms: u, vertexShader: lineVertex, fragmentShader: lineFragment, ...additive }));
    };
    this.lines = lines(head.edges, GOLD, 0.6);
    this.dustLines = lines(head.dustEdges, GOLD_LIGHT, 0.3);
    this.features = lines(head.features, GOLD_LIGHT, 0.75);
    if (this.look === "mask") {
      this.mask = new MaskSkin(head, this.uniforms);
      this.group.add(this.mask.group);
      this.scene.add(this.mask.traces);
      // мелкие яркие точки под сильным свечением дают квадратные ореолы — свечение мягче и выше порог
      this.bloom.strength = 1.0;
      this.bloom.radius = 0.6;
      this.bloom.threshold = 0.32;
    } else this.group.add(this.lines, this.dustLines, this.features, this.points);

    // Глаза — светящиеся кольца поверх сетки
    const ringTex = glowTexture(true), haloTex = glowTexture(false);
    this.eyes = this.look === "mask" ? [] : ["L", "R"].map((side) => { // у маски — пустые глазницы
      const c = head.eyes[side];
      const halo = new THREE.Sprite(new THREE.SpriteMaterial({ map: haloTex, ...additive }));
      const ring = new THREE.Sprite(new THREE.SpriteMaterial({ map: ringTex, ...additive }));
      halo.scale.set(5.5, 5.5, 1);
      const eye = { base: new THREE.Vector3(c[0], c[1], c[2] + 0.5), halo, ring };
      this.group.add(halo, ring);
      return eye;
    });

    // Пыль вокруг головы
    const dustN = 260, dust = new Float32Array(dustN * 3);
    for (let i = 0; i < dustN; i++) {
      const r = 14 + Math.random() * 22, a = Math.random() * Math.PI * 2, y = (Math.random() - 0.5) * 50;
      dust.set([Math.cos(a) * r, y, Math.sin(a) * r - 4], i * 3);
    }
    const dg = new THREE.BufferGeometry();
    dg.setAttribute("position", new THREE.BufferAttribute(dust, 3));
    dg.setAttribute("brightness", new THREE.BufferAttribute(new Float32Array(dustN).map(() => 0.15 + Math.random() * 0.35), 1));
    dg.setAttribute("seed", new THREE.BufferAttribute(new Float32Array(dustN).map(() => Math.random()), 1));
    this.dust = new THREE.Points(dg, this.points.material);
    if (!this.mask) this.scene.add(this.dust);

    // Состояние анимации
    this.weights = Object.fromEntries(this.morphNames.map((k) => [k, 0]));
    this.state = "loading";
    this.emotion = "нейтрально";
    this.emotionUntil = 0;
    this.mood = { tilt: 0, pitch: 0, cool: 0, glow: 1, gx: 0, gy: 0 };
    this.speech = [];          // очередь фраз: {start, fps, frames}
    this.mouth = { open: 0, round: 0, wide: 0 };
    this.blink = 0;
    this.nextBlink = 2;
    this.blinkStart = -1;
    this.gaze = { x: 0, y: 0, tx: 0, ty: 0, next: 0 };
    this.glow = 0.5;
    this.scanPhase = 0;
    this.assemble = 0;
    this.offsetX = 0;
    this.emotionScale = 1;
    this.clock = new THREE.Clock();
    this.t = 0;

    this.emotionRate = 5; // как быстро лицо меняет выражение
    this.resize();
    if (!opts.manual) {
      this.onResize = () => this.resize();
      window.addEventListener("resize", this.onResize);
      this.renderer.setAnimationLoop(() => this.frame());
    }
  }

  // смена облика в настройках: старое лицо останавливается и отдаёт видеопамять
  dispose() {
    this.disposed = true;
    if (this.onResize) window.removeEventListener("resize", this.onResize);
    this.renderer.setAnimationLoop(null);
    this.renderer.dispose();
    this.renderer.forceContextLoss(); // контекст WebGL освобождается сразу, а не когда-нибудь сборщиком мусора
  }

  resize() {
    if (this.disposed) return;
    const c = this.renderer.domElement;
    const w = this.opts.width || c.clientWidth, h = this.opts.height || c.clientHeight;
    this.renderer.setSize(w, h, false);
    this.composer.setSize(w, h);
    this.camera.aspect = w / h;
    // В узком окне голова должна целиком помещаться по ширине
    this.camera.position.z = 62 * (this.opts.distance || 1) * Math.max(1, 0.9 / this.camera.aspect); // distance: сцена урока — лицо мельче
    this.camera.updateProjectionMatrix();
    this.sky?.resize(this.camera.aspect, h);
  }

  setState(name) { if (STATES[name]) this.state = name; }

  setEmotion(name, hold = 12) {
    this.emotion = EMOTIONS[name] ? name : "нейтрально";
    this.emotionUntil = this.t + hold; // выражение держится, затем мягко уходит в нейтральное
  }

  // frames: [[open, round, wide], …] с частотой fps; start — момент начала звука (performance.now, мс)
  speak(frames, fps, start) { this.speech.push({ frames, fps, start }); }

  stopSpeaking() { this.speech = []; }

  speechSample(now) {
    while (this.speech.length) {
      const s = this.speech[0];
      const i = Math.floor((now - s.start) / 1000 * s.fps);
      if (i < 0) return null;
      if (i >= s.frames.length) { this.speech.shift(); continue; }
      return s.frames[i];
    }
    return null;
  }

  frame(manualDt) {
    const dt = this.opts.manual ? manualDt : Math.min(this.clock.getDelta(), 0.1);
    const t = (this.t += dt);
    const now = this.opts.manual ? (this.vnow += dt * 1000) : performance.now();
    const st = STATES[this.state];

    // сборка из облака точек; ролик задаёт её сам (assembleAt(t) → 0…1)
    this.assemble = this.assembleAt ? this.assembleAt(t) : Math.min(1, this.assemble + dt / 2.6);
    const ease = 1 - Math.pow(1 - this.assemble, 3);

    // эмоция
    const emo = EMOTIONS[t < this.emotionUntil ? this.emotion : "нейтрально"];
    const k = this.pose ? 1 : this.emotionScale; // сила выражений из настроек
    const target = Object.fromEntries(this.morphNames.map((n) => [n, ((this.pose || emo.morphs)[n] || 0) * k]));
    const m = this.mood;
    m.tilt = damp(m.tilt, (emo.tilt || 0) * k, 2.5, dt);
    m.pitch = damp(m.pitch, (emo.pitch || 0) * k + (st.lean || 0), 2.5, dt);
    m.cool = damp(m.cool, Math.min(1, (emo.cool || 0) * k), 2, dt);
    m.glow = damp(m.glow, 1 + ((emo.glow || 1) - 1) * k, 2, dt);

    // речь
    const s = this.speechSample(now);
    const mo = this.mouth;
    const [open, round, wide] = s || [0, 0, 0];
    mo.open = damp(mo.open, open, open > mo.open ? 28 : 16, dt);
    mo.round = damp(mo.round, round, 14, dt);
    mo.wide = damp(mo.wide, wide, 14, dt);
    target.jawOpen += mo.open * 0.85;
    target.mouthRound += mo.round * 0.9 * (0.4 + mo.open);
    target.mouthWide += mo.wide * 0.8 * (0.4 + mo.open);
    if (s) { target.browUpL += mo.open * 0.12; target.browUpR += mo.open * 0.12; }

    // моргание
    if (t > this.nextBlink && this.blinkStart < 0) this.blinkStart = t;
    if (this.blinkStart >= 0) {
      const p = (t - this.blinkStart) / 0.16;
      this.blink = p < 1 ? Math.sin(p * Math.PI) : 0;
      if (p >= 1) {
        this.blinkStart = -1;
        this.nextBlink = t + (Math.random() < 0.15 ? 0.25 : 2.2 + Math.random() * 4);
      }
    }
    target.blinkL += this.blink;
    target.blinkR += this.blink;

    for (const k of this.morphNames) this.weights[k] = damp(this.weights[k], Math.min(target[k], 1.2), k.startsWith("blink") ? 60 : k === "jawOpen" || k.startsWith("mouth") ? 30 : this.emotionRate, dt);

    // позиции точек: база + Σ вес·смещение, при запуске — сборка из рассыпанного облака
    const pos = this.pos, base = this.base, n3 = pos.length;
    pos.set(base);
    for (const k of this.morphNames) {
      const w = this.weights[k];
      if (w < 0.003) continue;
      const d = this.morphs[k];
      for (let i = 0; i < n3; i++) pos[i] += d[i] * w;
    }
    if (ease < 1) for (let i = 0; i < n3; i++) pos[i] = this.scatter[i] + (pos[i] - this.scatter[i]) * ease;
    this.posAttr.needsUpdate = true;
    this.mask?.update(pos);

    // взгляд: мелкие саккады, направление задаёт эмоция
    const g = this.gaze;
    if (t > g.next) {
      g.tx = (emo.gaze?.[0] || 0) + (Math.random() - 0.5) * 0.35;
      g.ty = (emo.gaze?.[1] || 0) + (Math.random() - 0.5) * 0.2;
      g.next = t + 0.8 + Math.random() * 2.5;
    }
    g.x = damp(g.x, g.tx, 18, dt);
    g.y = damp(g.y, g.ty, 18, dt);
    this.eyes.forEach((e, i) => {
      const bl = this.weights[i === 0 ? "blinkL" : "blinkR"];
      const wide = this.weights[i === 0 ? "eyeWideL" : "eyeWideR"];
      const sq = this.weights[i === 0 ? "squintL" : "squintR"];
      const open = Math.max(0.05, 1 - bl * 0.95 - sq * 0.3 + wide * 0.15);
      e.ring.position.set(e.base.x + g.x, e.base.y + g.y - (1 - open) * 0.25, e.base.z);
      e.halo.position.copy(e.ring.position);
      const glow = this.glow * m.glow;
      e.ring.scale.set(2.6 * (0.9 + 0.1 * glow), 2.6 * open * (0.9 + 0.1 * glow), 1);
      e.ring.material.opacity = Math.min(1, 0.45 + 0.4 * glow) * ease;
      e.halo.material.opacity = Math.min(1, 0.6 * glow) * ease * open;
    });

    // голова: дыхание, лёгкое покачивание, кивки в такт речи
    this.glow = damp(this.glow, st.glow * (0.96 + 0.04 * Math.sin(t * 1.3)), 3, dt);
    const nod = mo.open * 0.025;
    this.group.rotation.y = 0.07 * Math.sin(t * 0.21) + 0.025 * Math.sin(t * 0.57) + g.x * 0.08;
    this.group.rotation.x = 0.025 * Math.sin(t * 0.29) + m.pitch + nod;
    this.group.rotation.z = 0.015 * Math.sin(t * 0.17) + m.tilt;
    this.group.position.y = 0.15 * Math.sin(t * 1.2);
    this.group.position.x = damp(this.group.position.x, this.offsetX, 4, dt);
    if (this.mask) this.mask.traces.position.x = this.group.position.x; // дорожки — вместе с лицом

    this.scanPhase += dt * (st.scan ? 1 : 0);
    const u = this.uniforms;
    u.uTime.value = t;
    u.uGlow.value = this.glow * m.glow;
    u.uCool.value = m.cool;
    u.uScan.value = damp(u.uScan.value, st.scan ? 1 : 0, 3, dt);
    u.uScanY.value = 13 - ((this.scanPhase * 9) % 34);
    u.uAssemble.value = 0.15 + 0.85 * ease;

    this.dust.rotation.y = t * 0.02;
    this.sky.update(t, dt, this.group);
    this.onBeforeRender?.(t, dt);
    this.composer.render(dt);
  }
}
