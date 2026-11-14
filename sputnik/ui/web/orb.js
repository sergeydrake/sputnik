// Спутник-«планета»: шар из частиц с кольцом, глаза-огоньки и светящаяся линия рта.
// Тот же интерфейс, что у Face (setState, setEmotion, speak, frame), поэтому окно и ролик работают с обоими.
import * as THREE from "three";
import { EffectComposer } from "./vendor/jsm/postprocessing/EffectComposer.js";
import { RenderPass } from "./vendor/jsm/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "./vendor/jsm/postprocessing/UnrealBloomPass.js";
import { OutputPass } from "./vendor/jsm/postprocessing/OutputPass.js";
import { Sky } from "./sky.js";

const GOLD = new THREE.Color("#C9973B");
const GOLD_LIGHT = new THREE.Color("#E9C27A");
const BACKGROUND = new THREE.Color("#0D1730");
const R = 11; // радиус шара

// Выражения: глаза (высота, ширина, «улыбка» глаза дугой 0…1, наклон, сдвиг взгляда), рот (изгиб, ширина)
export const ORB_EMOTIONS = {
  "нейтрально": { eye: [1, 1, 0, 0], mouth: [0.18, 1] },
  "радость": { eye: [0.55, 1.1, 1, 0], mouth: [0.55, 1.15], glow: 1.15 },
  "ирония": { eye: [0.75, 1, 0, 0.12], eyeR: [0.4, 1.05, 0, -0.05], mouth: [0.25, 0.9], tilt: 0.06 },
  "удивление": { eye: [1.35, 1.2, 0, 0], mouth: [-0.05, 0.45], open: 0.5, glow: 1.15 },
  "грусть": { eye: [0.8, 0.95, 0, -0.25], mouth: [-0.35, 0.85], glow: 0.8, pitch: 0.06 },
  "задумчивость": { eye: [0.7, 1, 0, 0.05], mouth: [0.0, 0.7], gaze: [-0.5, 0.45], tilt: -0.05 },
  "сочувствие": { eye: [0.8, 1, 0, -0.18], mouth: [0.2, 0.85], tilt: 0.06 },
  "серьёзность": { eye: [0.55, 1.05, 0, 0.1], mouth: [0.0, 0.8] },
};

const STATES = {
  loading: { glow: 0.5 }, idle: { glow: 0.75 }, dialog: { glow: 0.95 }, listening: { glow: 1.2 },
  thinking: { glow: 1.0, spin: 1 }, speaking: { glow: 1.08 }, muted: { glow: 0.45 }, saving: { glow: 0.5, spin: 1 },
};

const damp = (cur, target, rate, dt) => cur + (target - cur) * (1 - Math.exp(-rate * dt));

const pointVertex = `
  attribute float seed;
  uniform float uTime, uSize, uPixelRatio, uGlow, uAssemble, uSpin, uRing;
  varying float vAlpha;
  void main() {
    vec3 n = normalize(position);
    float wob = 1.0 + 0.025 * sin(uTime * (0.7 + seed) + seed * 40.0) + 0.04 * uSpin * sin(uTime * 6.0 + n.y * 8.0);
    vec3 p = position * wob * mix(2.4 + seed * 1.5, 1.0, uAssemble);
    vec4 mv = modelViewMatrix * vec4(p, 1.0);
    vec3 nv = normalize(normalMatrix * n);
    float rim = pow(1.0 - abs(nv.z), 2.2);           // край шара ярче — объём без сетки
    float front = smoothstep(-0.4, 1.0, nv.z);
    float shade = mix(0.2 + 1.1 * rim + 0.25 * front, 1.25, uRing); // кольцу — ровная яркость
    vAlpha = shade * (0.7 + 0.3 * sin(uTime * (0.5 + seed * 2.0) + seed * 60.0)) * uGlow * uAssemble;
    gl_PointSize = uSize * uPixelRatio * (0.6 + 0.6 * seed) * (70.0 / -mv.z);
    gl_Position = projectionMatrix * mv;
  }`;

const pointFragment = `
  uniform vec3 uColor;
  varying float vAlpha;
  void main() {
    float r = length(gl_PointCoord - 0.5);
    float a = smoothstep(0.5, 0.0, r);
    vec3 c = uColor * a * a * vAlpha;
    gl_FragColor = vec4(c, max(c.r, max(c.g, c.b)));
  }`;

function glowTex(draw) {
  const s = 128, c = document.createElement("canvas");
  c.width = c.height = s;
  const g = c.getContext("2d");
  g.fillStyle = "#000"; g.fillRect(0, 0, s, s);
  draw(g, s);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

export class OrbFace {
  constructor(canvas, head, opts = {}) {
    this.opts = opts;
    this.vnow = 0;
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: "low-power", preserveDrawingBuffer: !!opts.manual });
    this.renderer.setClearColor(new THREE.Color().setRGB(BACKGROUND.r, BACKGROUND.g, BACKGROUND.b, THREE.SRGBColorSpace));
    this.renderer.setPixelRatio(opts.manual ? 1 : Math.min(window.devicePixelRatio, 2));
    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(30, 1, 1, 400);
    this.camera.position.set(0, -1, 62);
    this.composer = new EffectComposer(this.renderer);
    this.composer.addPass(new RenderPass(this.scene, this.camera));
    this.bloom = new UnrealBloomPass(new THREE.Vector2(256, 256), 0.75, 0.45, 0.3);
    this.composer.addPass(this.bloom);
    this.skyScene = new THREE.Scene();
    this.sky = new Sky(this.skyScene, this.renderer.getPixelRatio(), "gold", this.scene);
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
    const additive = { transparent: true, depthWrite: false, depthTest: false, blending: THREE.AdditiveBlending };

    // шар: точки по спирали Фибоначчи
    const n = 2600, pos = new Float32Array(n * 3), seed = new Float32Array(n);
    for (let i = 0; i < n; i++) {
      const y = 1 - (i + 0.5) / n * 2, r = Math.sqrt(1 - y * y), a = i * Math.PI * (3 - Math.sqrt(5));
      pos.set([Math.cos(a) * r * R, y * R, Math.sin(a) * r * R], i * 3);
      seed[i] = Math.random();
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    g.setAttribute("seed", new THREE.BufferAttribute(seed, 1));
    this.uniforms = { uTime: { value: 0 }, uSize: { value: 6.5 }, uPixelRatio: { value: this.renderer.getPixelRatio() },
      uGlow: { value: 0.5 }, uAssemble: { value: 0 }, uSpin: { value: 0 }, uRing: { value: 0 }, uColor: { value: GOLD_LIGHT } };
    this.ball = new THREE.Points(g, new THREE.ShaderMaterial({ uniforms: this.uniforms, vertexShader: pointVertex, fragmentShader: pointFragment, ...additive }));
    this.group.add(this.ball);

    // мягкое свечение внутри шара
    const core = glowTex((c, s) => {
      const gr = c.createRadialGradient(s / 2, s / 2, 0, s / 2, s / 2, s / 2);
      gr.addColorStop(0, "#151007"); gr.addColorStop(0.6, "#080603"); gr.addColorStop(1, "#000");
      c.fillStyle = gr; c.fillRect(0, 0, s, s);
    });
    this.core = new THREE.Sprite(new THREE.SpriteMaterial({ map: core, ...additive }));
    this.core.scale.set(R * 2.6, R * 2.6, 1);
    this.group.add(this.core);

    // кольцо-орбита из частиц
    const rn = 1700, rpos = new Float32Array(rn * 3), rseed = new Float32Array(rn);
    for (let i = 0; i < rn; i++) {
      const a = Math.random() * Math.PI * 2, rr = R * (1.32 + Math.random() * 0.2);
      rpos.set([Math.cos(a) * rr, (Math.random() - 0.5) * 0.25, Math.sin(a) * rr], i * 3);
      rseed[i] = Math.random();
    }
    const rg = new THREE.BufferGeometry();
    rg.setAttribute("position", new THREE.BufferAttribute(rpos, 3));
    rg.setAttribute("seed", new THREE.BufferAttribute(rseed, 1));
    this.ringUniforms = { ...this.uniforms, uColor: { value: GOLD_LIGHT }, uSize: { value: 4.6 }, uRing: { value: 1 } };
    this.ring = new THREE.Points(rg, new THREE.ShaderMaterial({ uniforms: this.ringUniforms, vertexShader: pointVertex, fragmentShader: pointFragment, ...additive }));
    this.ring.rotation.set(0.32, 0, -0.3); // как у Сатурна: почти с ребра, с наклоном
    this.scene.add(this.ring);

    // глаза: «капсула» и «дуга» (для улыбки), смешиваются по выражению
    const pill = glowTex((c, s) => {
      c.shadowColor = "#c9973b"; c.shadowBlur = 14; c.fillStyle = "#e9c27a";
      c.beginPath(); c.roundRect(s * 0.34, s * 0.18, s * 0.32, s * 0.64, s * 0.16); c.fill();
    });
    const arc = glowTex((c, s) => {
      c.shadowColor = "#c9973b"; c.shadowBlur = 14; c.strokeStyle = "#e9c27a"; c.lineWidth = s * 0.13; c.lineCap = "round";
      c.beginPath(); c.arc(s / 2, s * 0.66, s * 0.27, Math.PI * 1.12, Math.PI * 1.88); c.stroke();
    });
    this.eyes = [-1, 1].map((side) => {
      const p = new THREE.Sprite(new THREE.SpriteMaterial({ map: pill, ...additive }));
      const a = new THREE.Sprite(new THREE.SpriteMaterial({ map: arc, ...additive }));
      this.group.add(p, a);
      return { side, pill: p, arc: a, h: 1, w: 1, smile: 0, tilt: 0 };
    });

    // рот: линия из точек по кривой; при речи раскрывается в овал
    this.mouthN = 64;
    const mg = new THREE.BufferGeometry();
    mg.setAttribute("position", new THREE.BufferAttribute(new Float32Array(this.mouthN * 3), 3));
    this.mouthLine = new THREE.Line(mg, new THREE.LineBasicMaterial({ color: GOLD_LIGHT, ...additive }));
    this.mouthGlow = new THREE.Points(mg, new THREE.PointsMaterial({ color: GOLD_LIGHT, size: 0.45, ...additive }));
    this.group.add(this.mouthLine, this.mouthGlow);

    this.state = "loading";
    this.emotion = "нейтрально";
    this.emotionUntil = 0;
    this.emotionScale = 1;
    this.emotionRate = 6;
    this.mood = { tilt: 0, pitch: 0, glow: 1, gx: 0, gy: 0, curve: 0.18, width: 1, open: 0 };
    this.speech = [];
    this.mouth = { open: 0, round: 0, wide: 0 };
    this.blink = 0; this.nextBlink = 2; this.blinkStart = -1;
    this.gaze = { x: 0, y: 0, tx: 0, ty: 0, next: 0 };
    this.glow = 0.5;
    this.assemble = 0;
    this.offsetX = 0;
    this.clock = new THREE.Clock();
    this.t = 0;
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
    this.camera.position.z = 62 * (this.opts.distance || 1) * Math.max(1, 0.9 / this.camera.aspect); // distance: сцена урока — лицо мельче
    this.camera.updateProjectionMatrix();
    this.sky?.resize(this.camera.aspect, h);
  }

  setState(name) { if (STATES[name]) this.state = name; }

  setEmotion(name, hold = 12) {
    this.emotion = ORB_EMOTIONS[name] ? name : "нейтрально";
    this.emotionUntil = this.t + hold;
  }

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
    this.assemble = this.assembleAt ? this.assembleAt(t) : Math.min(1, this.assemble + dt / 2.2);
    const ease = 1 - Math.pow(1 - this.assemble, 3);

    const emo = ORB_EMOTIONS[t < this.emotionUntil ? this.emotion : "нейтрально"];
    const k = this.emotionScale, rate = this.emotionRate, m = this.mood;
    m.tilt = damp(m.tilt, (emo.tilt || 0) * k, 3, dt);
    m.pitch = damp(m.pitch, (emo.pitch || 0) * k, 3, dt);
    m.glow = damp(m.glow, 1 + ((emo.glow || 1) - 1) * k, 2, dt);
    m.curve = damp(m.curve, emo.mouth[0] * k, rate, dt);
    m.width = damp(m.width, emo.mouth[1], rate, dt);
    m.open = damp(m.open, (emo.open || 0) * k, rate, dt);

    // речь
    const s = this.speechSample(now);
    const [open, round, wide] = s || [0, 0, 0];
    const mo = this.mouth;
    mo.open = damp(mo.open, open, open > mo.open ? 28 : 16, dt);
    mo.round = damp(mo.round, round, 14, dt);
    mo.wide = damp(mo.wide, wide, 14, dt);

    // моргание и взгляд
    if (t > this.nextBlink && this.blinkStart < 0) this.blinkStart = t;
    if (this.blinkStart >= 0) {
      const p = (t - this.blinkStart) / 0.16;
      this.blink = p < 1 ? Math.sin(p * Math.PI) : 0;
      if (p >= 1) { this.blinkStart = -1; this.nextBlink = t + (Math.random() < 0.15 ? 0.25 : 2.2 + Math.random() * 4); }
    }
    const gz = this.gaze;
    if (t > gz.next) {
      gz.tx = (emo.gaze?.[0] || 0) + (Math.random() - 0.5) * 0.4;
      gz.ty = (emo.gaze?.[1] || 0) + (Math.random() - 0.5) * 0.25;
      gz.next = t + 0.8 + Math.random() * 2.5;
    }
    gz.x = damp(gz.x, gz.tx, 14, dt);
    gz.y = damp(gz.y, gz.ty, 14, dt);

    // глаза: на передней поверхности шара, сдвигаются со взглядом
    this.glow = damp(this.glow, st.glow * (0.96 + 0.04 * Math.sin(t * 1.3)), 3, dt);
    const glow = this.glow * m.glow;
    for (const e of this.eyes) {
      const spec = (e.side > 0 && emo.eyeR) || emo.eye;
      e.h = damp(e.h, 1 + (spec[0] - 1) * k, rate, dt);
      e.w = damp(e.w, spec[1], rate, dt);
      e.smile = damp(e.smile, spec[2] * k, rate, dt);
      e.tilt = damp(e.tilt, spec[3] * k * e.side, rate, dt);
      const x = e.side * 3.4 + gz.x * 1.6, y = 2.0 + gz.y * 1.4 + mo.open * 0.25;
      const open = Math.max(0.08, 1 - this.blink);
      const sz = 4.2;
      for (const sp of [e.pill, e.arc]) {
        sp.position.set(x, y, R + 0.3);
        sp.material.rotation = e.tilt;
      }
      e.pill.scale.set(sz * e.w, sz * e.h * open * (1 - e.smile * 0.7), 1);
      e.arc.scale.set(sz * e.w * 1.1, sz * e.w * 1.1 * open, 1);
      const arcK = Math.min(1, Math.max(0, (e.smile - 0.35) / 0.3));
      e.pill.material.opacity = Math.min(0.85, 0.45 + 0.35 * glow) * ease * (1 - arcK);
      e.arc.material.opacity = Math.min(0.85, 0.45 + 0.35 * glow) * ease * arcK;
    }

    // рот: дуга (изгиб по выражению), при речи — овал
    const arr = this.mouthLine.geometry.attributes.position.array;
    const w = 2.6 * m.width * (1 + mo.wide * 0.35 - mo.round * 0.35);
    const openY = 0.15 + mo.open * 1.6 + m.open;
    for (let i = 0; i < this.mouthN; i++) {
      const a = (i / (this.mouthN - 1)) * Math.PI * 2;
      const x = Math.cos(a) * w;
      const u = x / Math.max(w, 0.01);
      const curve = -m.curve * 1.6 * (1 - u * u); // улыбка — уголки выше середины
      const yy = Math.sin(a) * openY * 0.5 * (Math.sin(a) < 0 ? 1 : 0.35);
      arr.set([x, -3.6 + curve + yy, R + 0.25], i * 3);
    }
    this.mouthLine.geometry.attributes.position.needsUpdate = true;
    this.mouthLine.material.opacity = Math.min(0.9, 0.45 + 0.4 * glow) * ease;
    this.mouthGlow.material.opacity = 0.3 * ease;

    // покачивание, кивки, сборка
    this.group.rotation.y = 0.12 * Math.sin(t * 0.21) + gz.x * 0.12;
    this.group.rotation.x = 0.04 * Math.sin(t * 0.29) + m.pitch + mo.open * 0.03;
    this.group.rotation.z = 0.02 * Math.sin(t * 0.17) + m.tilt;
    this.group.position.y = 0.2 * Math.sin(t * 1.2);
    this.group.position.x = damp(this.group.position.x, this.offsetX, 4, dt);
    // сдвинутое вбок лицо камера видит сбоку, и кажется, что оно смотрит в сторону, — поворачиваем его к зрителю
    this.group.rotation.y += Math.atan2(-this.group.position.x, this.camera.position.z);
    this.ring.rotation.y += dt * (0.08 + (st.spin ? 0.6 : 0));
    this.ring.position.copy(this.group.position);

    const u = this.uniforms;
    u.uTime.value = t;
    u.uGlow.value = glow;
    u.uAssemble.value = 0.05 + 0.95 * ease;
    u.uSpin.value = damp(u.uSpin.value, st.spin ? 1 : 0, 3, dt);
    this.core.material.opacity = 0.35 * glow * ease;

    this.update?.(t, dt, { ease, glow, mouth: mo, spin: u.uSpin.value }); // облик на основе этого (sputnik.js)
    this.sky.update(t, dt, this.group);
    this.onBeforeRender?.(t, dt);
    this.composer.render(dt);
  }
}
