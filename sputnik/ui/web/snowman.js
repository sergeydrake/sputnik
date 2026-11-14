// Облик «Снеговик»: мультяшный и мягкий — большая голова, блестящие глаза с бликами, румяные щёки, улыбка,
// короткая морковка, синее эмалированное ведёрко, ручки-веточки в красных варежках, шарф на ветру.
// Вокруг — лёгкое голубое свечение и искорки. Эмоции и моргание берутся из «Планеты» (orb.js):
// облик наследует OrbFace и рисует своё тело. Первый вариант (реалистичный, с угольками) выглядел страшновато.
import * as THREE from "three";
import { OrbFace } from "./orb.js";

const HEAD = new THREE.Vector3(0, 4, 0);
const HR = 7.5; // радиус головы — голова больше туловища, как у игрушки
const SCALE = 0.8, LIFT = 1.5; // весь снеговик в кадре: нижний ком уходит в сугроб

function canvasTex(size, draw) {
  const c = document.createElement("canvas");
  c.width = c.height = size;
  draw(c.getContext("2d"), size);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

const radial = (stops) => canvasTex(128, (g, s) => {
  const gr = g.createRadialGradient(s / 2, s / 2, 0, s / 2, s / 2, s / 2);
  stops.forEach(([o, c]) => gr.addColorStop(o, c));
  g.fillStyle = gr; g.fillRect(0, 0, s, s);
});

// шарф и варежки: красная вязка с белыми полосками
function knitTexture() {
  const c = document.createElement("canvas");
  c.width = 64; c.height = 256;
  const g = c.getContext("2d");
  g.fillStyle = "#C8323C"; g.fillRect(0, 0, 64, 256);
  g.fillStyle = "#F6EEE4";
  for (let y = 22; y < 256; y += 64) g.fillRect(0, y, 64, 12);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  return t;
}

// точка на поверхности головы по углам (вправо, вверх от центра лица)
function onHead(ax, ay, lift = 0) {
  const d = new THREE.Vector3(Math.sin(ax) * Math.cos(ay), Math.sin(ay), Math.cos(ax) * Math.cos(ay));
  return HEAD.clone().addScaledVector(d, HR + lift);
}

const sparkVertex = `
  attribute vec3 seed;
  uniform float uTime, uPixel, uAlpha;
  varying float vAlpha;
  void main() {
    float a = seed.x * 6.2832 + uTime * 0.05 * (seed.z - 0.5);
    float y = mod(seed.y * 34.0 + uTime * (0.4 + seed.z * 0.6), 34.0) - 16.0;
    float r = 11.0 + seed.z * 6.0;
    vec3 p = vec3(cos(a) * r, y, sin(a) * r * 0.5 - 3.0);
    vec4 mv = modelViewMatrix * vec4(p, 1.0);
    float tw = pow(0.5 + 0.5 * sin(uTime * (1.0 + seed.z * 2.0) + seed.x * 60.0), 3.0);
    vAlpha = tw * smoothstep(-16.0, -10.0, y) * (1.0 - smoothstep(12.0, 18.0, y)) * uAlpha;
    gl_PointSize = (3.0 + 4.0 * seed.z) * uPixel * (62.0 / -mv.z);
    gl_Position = projectionMatrix * mv;
  }`;

const sparkFragment = `
  varying float vAlpha;
  void main() {
    vec2 q = gl_PointCoord - 0.5;
    float core = smoothstep(0.5, 0.0, length(q));
    float rays = max(smoothstep(0.08, 0.0, abs(q.x)), smoothstep(0.08, 0.0, abs(q.y))) * smoothstep(0.5, 0.1, length(q));
    float a = (core * core + rays * 0.6) * vAlpha;
    gl_FragColor = vec4(vec3(0.85, 0.92, 1.0) * a, a);
  }`;

export class SnowmanFace extends OrbFace {
  constructor(canvas, head, opts = {}) {
    super(canvas, head, opts);
    // от «Планеты» нужны только выражения — её шар, кольцо, глаза-огоньки и линию рта прячем
    this.ball.visible = this.ring.visible = this.core.visible = false;
    for (const e of this.eyes) e.pill.visible = e.arc.visible = false;
    this.mouthLine.visible = this.mouthGlow.visible = false;
    // снеговик сплошной: небо — первым, снеговик поверх (как у «Спутника»)
    const [scenePass, bloomPass, skyPass, overlayPass, outputPass] = this.composer.passes;
    skyPass.clear = true;
    scenePass.clear = false;
    scenePass.clearDepth = true;
    this.composer.passes = [skyPass, scenePass, bloomPass, overlayPass, outputPass];
    this.bloom.strength = 0.45;
    this.bloom.threshold = 0.88; // светятся блики глаз и искорки, а не весь снег

    // мягкий свет почти без резких теней: снег светлый и «воздушный»
    this.scene.add(new THREE.HemisphereLight("#E4ECFF", "#8A96C4", 1.7));
    const moon = new THREE.DirectionalLight("#FFFFFF", 1.1);
    moon.position.set(-20, 25, 40);
    this.scene.add(moon);
    const warm = new THREE.DirectionalLight("#FFC890", 0.45);
    warm.position.set(30, -5, 25);
    this.scene.add(warm);

    const snow = new THREE.MeshStandardMaterial({ color: "#F6F9FF", roughness: 1, emissive: "#7C8FC0", emissiveIntensity: 0.32 });
    const ink = new THREE.MeshStandardMaterial({ color: "#1B1A26", roughness: 0.18, metalness: 0.1 });
    const shine = new THREE.MeshBasicMaterial({ color: "#FFFFFF" });
    const twig = new THREE.MeshStandardMaterial({ color: "#6B4630", roughness: 0.9 });
    const carrot = new THREE.MeshStandardMaterial({ color: "#F08236", roughness: 0.5, emissive: "#5A2008", emissiveIntensity: 0.3 });
    const enamel = new THREE.MeshStandardMaterial({ color: "#3E74C4", roughness: 0.3, metalness: 0.1 });
    const white = new THREE.MeshStandardMaterial({ color: "#F4F6FB", roughness: 0.35 });
    const knit = new THREE.MeshStandardMaterial({ map: knitTexture(), roughness: 0.9 });
    const mouthMat = new THREE.MeshStandardMaterial({ color: "#4A2433", roughness: 0.6, side: THREE.DoubleSide });

    this.body = new THREE.Group();
    this.group.add(this.body);

    // лёгкое свечение вокруг снеговика
    const halo = radial([[0, "rgba(190,215,255,0.55)"], [0.45, "rgba(140,175,255,0.18)"], [1, "rgba(0,0,0,0)"]]);
    this.halo = new THREE.Sprite(new THREE.SpriteMaterial({ map: halo, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending }));
    this.halo.scale.set(46, 52, 1);
    this.halo.position.set(0, 0, -12);
    this.halo.renderOrder = -5;
    this.body.add(this.halo);

    const ball = (r, y) => {
      const m = new THREE.Mesh(new THREE.SphereGeometry(r, 64, 48), snow);
      m.position.y = y;
      this.body.add(m);
      return m;
    };
    ball(9.5, -20.5);
    this.torso = ball(7.2, -8.6);
    ball(HR, HEAD.y);

    // синее ведёрко набекрень с белым ободком
    this.bucket = new THREE.Group();
    const pail = new THREE.Mesh(new THREE.CylinderGeometry(2.7, 3.5, 3.3, 40), enamel);
    const rim = new THREE.Mesh(new THREE.TorusGeometry(3.5, 0.3, 10, 48), white);
    rim.rotation.x = Math.PI / 2;
    rim.position.y = -1.65;
    const top = new THREE.Mesh(new THREE.TorusGeometry(2.7, 0.22, 10, 48), white);
    top.rotation.x = Math.PI / 2;
    top.position.y = 1.65;
    this.bucket.add(pail, rim, top);
    this.bucket.position.set(1.2, HEAD.y + HR + 0.6, -0.8);
    this.bucket.rotation.z = -0.28;
    this.body.add(this.bucket);

    // глаза: блестящие овалы с двумя бликами; на радости — дуги «^ ^»
    this.cuteEyes = [-1, 1].map((side) => {
      const g = new THREE.Group();
      const ball = new THREE.Mesh(new THREE.SphereGeometry(1, 32, 24), ink);
      ball.scale.set(0.95, 1.25, 0.55);
      const big = new THREE.Mesh(new THREE.SphereGeometry(0.34, 16, 12), shine);
      big.position.set(-0.32, 0.45, 0.5);
      const small = new THREE.Mesh(new THREE.SphereGeometry(0.15, 12, 8), shine);
      small.position.set(0.3, -0.35, 0.5);
      const open = new THREE.Group();
      open.add(ball, big, small);
      const arc = new THREE.Mesh(new THREE.TorusGeometry(0.85, 0.24, 10, 28, Math.PI), ink);
      arc.position.y = -0.3;
      g.add(open, arc);
      this.body.add(g);
      // бровь — только при сильной эмоции (грусть, удивление); в покое её нет, так добрее
      const browMat = new THREE.MeshStandardMaterial({ color: "#3A3040", roughness: 0.6, transparent: true, opacity: 0 });
      const brow = new THREE.Mesh(new THREE.CapsuleGeometry(0.16, 1.3, 4, 8), browMat);
      this.body.add(brow);
      return { side, g, open, arc, brow };
    });

    // румяные щёки
    const blush = radial([[0, "rgba(255,130,150,0.75)"], [0.5, "rgba(255,130,150,0.3)"], [1, "rgba(255,130,150,0)"]]);
    this.cheeks = [-1, 1].map((side) => {
      const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: blush, transparent: true, depthWrite: false }));
      s.scale.set(2.8, 1.9, 1);
      s.position.copy(onHead(side * 0.58, -0.2, 0.25));
      this.body.add(s);
      return s;
    });

    // короткая круглая морковка, чуть вбок
    const nose = new THREE.Mesh(new THREE.ConeGeometry(0.7, 2.6, 20), carrot);
    const tip = new THREE.Mesh(new THREE.SphereGeometry(0.7, 20, 12), carrot);
    tip.position.y = -1.3;
    const noseGroup = new THREE.Group();
    noseGroup.add(nose, tip);
    const noseDir = new THREE.Vector3(0.3, -0.08, 1).normalize();
    noseGroup.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), noseDir);
    noseGroup.position.copy(onHead(0, -0.04, -0.2)).addScaledVector(noseDir, 1.4);
    this.body.add(noseGroup);

    // рот — сплошная улыбка, лежит на поверхности головы; геометрия пересчитывается по выражению и речи
    this.mouth3d = new THREE.Mesh(new THREE.BufferGeometry(), mouthMat);
    this.body.add(this.mouth3d);

    // две пуговки
    [0.95, 1.35].forEach((a) => { // ниже шарфа
      const m = new THREE.Mesh(new THREE.SphereGeometry(0.62, 16, 12), ink);
      m.position.copy(this.torso.position).addScaledVector(new THREE.Vector3(0, Math.cos(a), Math.sin(a)), 7.2);
      this.body.add(m);
    });

    // ручки-веточки в варежках
    this.arms = [-1, 1].map((side) => {
      const arm = new THREE.Group();
      const stick = new THREE.Mesh(new THREE.CapsuleGeometry(0.32, 5.2, 4, 8), twig);
      stick.position.y = 2.8;
      const twigLet = new THREE.Mesh(new THREE.CapsuleGeometry(0.18, 1.4, 4, 8), twig);
      twigLet.position.set(side * 0.7, 3.4, 0);
      twigLet.rotation.z = -side * 0.8;
      const mitten = new THREE.Mesh(new THREE.SphereGeometry(1.15, 20, 14), knit);
      mitten.scale.set(1, 1.2, 0.85);
      mitten.position.y = 6.3;
      const thumb = new THREE.Mesh(new THREE.SphereGeometry(0.5, 12, 10), knit);
      thumb.position.set(-side * 0.95, 5.9, 0.2);
      const cuff = new THREE.Mesh(new THREE.TorusGeometry(0.85, 0.3, 8, 20), white);
      cuff.rotation.x = Math.PI / 2;
      cuff.position.y = 5.2;
      arm.add(stick, twigLet, mitten, thumb, cuff);
      arm.position.set(side * 6.4, -6.8, 0.5);
      this.body.add(arm);
      return { side, arm };
    });

    // пушистый шарф: кольцо на шее и два конца на ветру
    const wrap = new THREE.Mesh(new THREE.TorusGeometry(4.5, 1.45, 18, 48), knit);
    wrap.rotation.x = Math.PI / 2 - 0.1;
    wrap.position.y = -2.4;
    this.body.add(wrap);
    this.tails = [[2.4, 0.15], [3.7, -0.1]].map(([x, phase]) => {
      const root = new THREE.Group();
      root.position.set(x, wrap.position.y - 0.5, 4.2);
      this.body.add(root);
      let parent = root;
      const segs = [];
      for (let i = 0; i < 5; i++) {
        const seg = new THREE.Group();
        const piece = new THREE.Mesh(new THREE.BoxGeometry(1.9, 1.15, 0.5), knit);
        piece.position.y = -0.55;
        seg.add(piece);
        seg.position.y = i ? -1.1 : 0;
        parent.add(seg);
        parent = seg;
        segs.push(seg);
      }
      return { segs, phase };
    });

    // искорки вокруг
    const ns = 46, seed = new Float32Array(ns * 3).map(() => Math.random());
    const sg = new THREE.BufferGeometry();
    sg.setAttribute("position", new THREE.BufferAttribute(new Float32Array(ns * 3), 3));
    sg.setAttribute("seed", new THREE.BufferAttribute(seed, 3));
    this.sparkU = { uTime: { value: 0 }, uPixel: { value: this.renderer.getPixelRatio() }, uAlpha: { value: 0 } };
    this.sparks = new THREE.Points(sg, new THREE.ShaderMaterial({ uniforms: this.sparkU, vertexShader: sparkVertex,
      fragmentShader: sparkFragment, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending }));
    this.sparks.frustumCulled = false;
    this.body.add(this.sparks);

    this.armLift = 0;
  }

  // улыбка: верхний и нижний край по ширине рта; уголки вверх по изгибу, середина раскрывается при речи
  buildMouth(width, curve, open) {
    const n = 18, pts = [];
    const edge = (u) => curve * 0.9 * u * u;
    for (let i = 0; i <= n; i++) { const u = (i / n) * 2 - 1; pts.push([u * width, edge(u)]); }
    for (let i = n; i >= 0; i--) {
      const u = (i / n) * 2 - 1;
      const thick = 0.3 * (1 - u * u) + 0.06;
      pts.push([u * width, edge(u) - thick - open * 1.7 * Math.sqrt(Math.max(0, 1 - u * u))]);
    }
    const shape = new THREE.Shape(pts.map(([x, y]) => new THREE.Vector2(x, y)));
    const geom = new THREE.ShapeGeometry(shape, 4);
    // натянуть на сферу головы
    const pos = geom.attributes.position, center = onHead(0, -0.33, 0.06);
    for (let i = 0; i < pos.count; i++) {
      const x = pos.getX(i), y = center.y + pos.getY(i) - curve * 0.3;
      const dy = y - HEAD.y;
      pos.setXYZ(i, x, y, HEAD.z + Math.sqrt(Math.max(0, (HR + 0.06) ** 2 - x * x - dy * dy)));
    }
    geom.computeVertexNormals();
    this.mouth3d.geometry.dispose();
    this.mouth3d.geometry = geom;
  }

  update(t, dt, { ease, glow, mouth, spin }) {
    this.body.scale.setScalar(Math.max(0.001, ease * SCALE));
    this.body.position.y = LIFT - (1 - ease) * 6;
    this.halo.material.opacity = ease * (0.75 + 0.25 * Math.sin(t * 0.8)) * Math.min(1.2, glow);
    this.sparkU.uTime.value = t;
    this.sparkU.uAlpha.value = ease * (0.7 + 0.5 * spin);
    const m = this.mood, mo = this.mouth;
    const emotion = t < this.emotionUntil ? this.emotion : "нейтрально";

    for (const e of this.cuteEyes) {
      const src = this.eyes[e.side < 0 ? 0 : 1];
      const ax = e.side * 0.3 + this.gaze.x * 0.04, ay = 0.13 + this.gaze.y * 0.03;
      e.g.position.copy(onHead(ax, ay, -0.15));
      e.g.rotation.set(-ay, ax, src.tilt * 0.8);
      const happy = Math.min(1, Math.max(0, (src.smile - 0.35) / 0.3)); // радость — глаза-дуги
      const open = Math.max(0.1, 1 - this.blink);
      e.open.visible = happy < 0.5;
      e.arc.visible = happy >= 0.5;
      e.open.scale.set(src.w, Math.max(0.12, src.h * open), 1);
      e.arc.scale.set(src.w, open, 1);
      // бровь видна только при сильной эмоции
      const strength = Math.min(1, Math.abs(src.tilt) * 4 + Math.max(0, src.h - 1.1) * 3);
      e.brow.material.opacity = strength * 0.9;
      e.brow.position.copy(onHead(e.side * 0.3, 0.36 + (src.h - 1) * 0.15, 0.05));
      e.brow.rotation.set(0, e.side * 0.3, Math.PI / 2 + src.tilt * 2.2);
    }
    for (const c of this.cheeks) c.material.opacity = 0.8 + 0.2 * (emotion === "радость" ? 1 : 0);

    const width = 1.9 * m.width * (1 + mo.wide * 0.25 - mo.round * 0.45);
    const curve = m.curve * (m.curve < 0 ? 2.2 : 1.3); // грусть — уголки заметно вниз
    this.buildMouth(width, Math.max(-0.8, Math.min(0.8, curve)), mo.open * 0.75 + m.open * 0.8);

    // руки: радость — вверх, грусть — опущены; в разговоре чуть покачиваются
    const lift = emotion === "радость" ? 0.55 : emotion === "грусть" ? -0.3 : emotion === "удивление" ? 0.35 : 0;
    this.armLift += (lift - this.armLift) * (1 - Math.exp(-3 * dt));
    for (const a of this.arms) {
      a.arm.rotation.z = -a.side * (1.0 - this.armLift) + Math.sin(t * 1.3 + a.side) * 0.05 + mo.open * 0.06 * a.side;
      a.arm.rotation.x = 0.2;
    }

    // шарф на ветру: порывы плюс метель из игры «Вьюга» (sky.winter.wind)
    const wind = 0.25 + 0.2 * Math.sin(t * 0.4) * Math.sin(t * 0.23) + (this.sky.winter?.wind || 0) * 1.5 + spin * 0.3;
    for (const tail of this.tails) {
      tail.segs.forEach((seg, i) => {
        seg.rotation.z = (0.05 + wind * 0.12) * (i + 1) * 0.35 + Math.sin(t * (2.2 + wind * 3) - i * 0.7 + tail.phase) * 0.06 * (1 + wind * 2);
        seg.rotation.x = (i ? 0.06 : -0.55) - Math.sin(t * 1.7 - i * 0.6 + tail.phase) * 0.04; // по животу вниз
      });
    }
    // думает — ведёрко слегка покачивается
    this.bucket.rotation.z = -0.28 + spin * 0.06 * Math.sin(t * 3);
  }
}
