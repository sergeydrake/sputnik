// Облик «Синяя маска»: лицо из пунктира точек вдоль рёбер сетки, пустые глазницы, синее свечение
// и дорожки «микросхемы» по бокам с бегущими к лицу импульсами. Точки пунктира — смеси двух вершин
// сетки, поэтому мимика и губы двигают маску так же, как золотую сетку.
import * as THREE from "three";

export const BLUE = new THREE.Color("#1f6fff");
export const BLUE_LIGHT = new THREE.Color("#5cbcff");
export const MASK_BACKGROUND = new THREE.Color("#06122b");

const FACE_KINDS = new Set([0]); // только сетка лица: без «пыли», затылка, ушей и шеи
const STEP = 0.26; // шаг пунктира

const dotVertex = `
  attribute float brightness;
  attribute float seed;
  uniform float uTime, uSize, uPixelRatio, uGlow, uScanY, uScan, uAssemble;
  varying float vAlpha;
  varying float vSeed;
  void main() {
    vec4 mv = modelViewMatrix * vec4(position, 1.0);
    float front = smoothstep(-3.0, 7.5, position.z);
    float twinkle = 0.8 + 0.2 * sin(uTime * (0.8 + seed * 2.0) + seed * 50.0);
    float scan = uScan * exp(-pow((position.y - uScanY) / 1.4, 2.0)) * 1.6;
    vAlpha = brightness * twinkle * (0.75 + 0.75 * front) * uGlow * (1.0 + scan) * uAssemble;
    vSeed = seed;
    gl_PointSize = uSize * uPixelRatio * (0.6 + 0.4 * brightness) * (70.0 / -mv.z);
    gl_Position = projectionMatrix * mv;
  }`;

const dotFragment = `
  uniform vec3 uColorA, uColorB;
  varying float vAlpha;
  varying float vSeed;
  void main() {
    float r = length(gl_PointCoord - 0.5);
    float a = smoothstep(0.5, 0.0, r);
    a = a * a * 0.75 + smoothstep(0.2, 0.0, r) * 0.45; // мягкая точка без резкого ядра
    vec3 col = mix(uColorA, uColorB, vSeed * 0.6);
    vec3 c = col * a * vAlpha;
    gl_FragColor = vec4(c, max(c.r, max(c.g, c.b)));
  }`;

const traceVertex = `
  attribute float dist;
  attribute float total;
  attribute float seed;
  attribute float pad;
  uniform float uTime, uPixelRatio, uGlow;
  varying float vAlpha;
  void main() {
    // импульс бежит от края кадра к лицу; к дальнему концу дорожка гаснет
    float phase = fract((dist / 9.0) + uTime * (0.35 + seed * 0.25) + seed * 7.0);
    float pulse = exp(-pow((1.0 - phase) * 9.0, 2.0)) * 2.2;
    float fade = 1.0 - smoothstep(total * 0.55, total, dist);
    vAlpha = (0.3 + pulse + pad * 1.2) * fade * uGlow;
    vec4 mv = modelViewMatrix * vec4(position, 1.0);
    gl_PointSize = (1.6 + pad * 4.0 + pulse * 1.0) * uPixelRatio * (70.0 / -mv.z);
    gl_Position = projectionMatrix * mv;
  }`;

const traceFragment = `
  uniform vec3 uColor;
  varying float vAlpha;
  void main() {
    float r = length(gl_PointCoord - 0.5);
    float a = smoothstep(0.5, 0.05, r);
    vec3 c = uColor * a * vAlpha;
    gl_FragColor = vec4(c, max(c.r, max(c.g, c.b)));
  }`;

export class MaskSkin {
  constructor(head, uniforms) {
    const additive = { transparent: true, depthWrite: false, depthTest: false, blending: THREE.AdditiveBlending };
    const p = head.positions, kinds = head.kinds;
    const eyes = [head.eyes.L, head.eyes.R];
    const inEye = (x, y, z) => z > 1.5 && eyes.some((c) => ((x - c[0]) / 1.75) ** 2 + ((y - c[1] + 0.05) / 0.95) ** 2 < 1);
    // прореживание: не больше одной точки на клетку сетки — иначе на носу и губах точки слипаются в пятно
    const cells = new Set(), cell = STEP * 0.85;

    // пунктир по рёбрам лица; вершины тоже точки
    const I = [], J = [], A = [];
    const add = (i, j, a) => {
      const x = p[i * 3] * (1 - a) + p[j * 3] * a, y = p[i * 3 + 1] * (1 - a) + p[j * 3 + 1] * a, z = p[i * 3 + 2] * (1 - a) + p[j * 3 + 2] * a;
      if (inEye(x, y, z)) return;
      const key = `${Math.round(x / cell)},${Math.round(y / cell)},${Math.round(z / cell)}`;
      if (cells.has(key)) return;
      cells.add(key);
      I.push(i); J.push(j); A.push(a);
    };
    const seen = new Set();
    for (const edges of [head.edges]) {
      for (let e = 0; e < edges.length; e += 2) {
        const i = edges[e], j = edges[e + 1];
        if (!FACE_KINDS.has(kinds[i]) || !FACE_KINDS.has(kinds[j])) continue;
        const key = i < j ? `${i}-${j}` : `${j}-${i}`;
        if (seen.has(key)) continue;
        seen.add(key);
        const len = Math.hypot(p[i * 3] - p[j * 3], p[i * 3 + 1] - p[j * 3 + 1], p[i * 3 + 2] - p[j * 3 + 2]);
        const steps = Math.max(1, Math.round(len / STEP));
        for (let s = 1; s < steps; s++) add(i, j, s / steps);
      }
    }
    for (let i = 0; i < head.count; i++) if (FACE_KINDS.has(kinds[i])) add(i, i, 0);
    this.I = Uint16Array.from(I); this.J = Uint16Array.from(J); this.A = Float32Array.from(A);
    const n = this.A.length;
    this.pos = new Float32Array(n * 3);
    const g = new THREE.BufferGeometry();
    this.attr = new THREE.BufferAttribute(this.pos, 3);
    this.attr.setUsage(THREE.DynamicDrawUsage);
    g.setAttribute("position", this.attr);
    g.setAttribute("brightness", new THREE.BufferAttribute(new Float32Array(n).map(() => 0.85 + Math.random() * 0.3), 1));
    g.setAttribute("seed", new THREE.BufferAttribute(new Float32Array(n).map(() => Math.random()), 1));
    const u = { ...uniforms, uSize: { value: 6.2 }, uColorA: { value: BLUE_LIGHT }, uColorB: { value: BLUE } };
    this.dots = new THREE.Points(g, new THREE.ShaderMaterial({ uniforms: u, vertexShader: dotVertex, fragmentShader: dotFragment, ...additive }));
    this.dots.frustumCulled = false;
    this.group = new THREE.Group();
    // мягкое синее свечение под маской — как подсветка поверхности на референсе
    const c = document.createElement("canvas");
    c.width = c.height = 128;
    const g2 = c.getContext("2d");
    const grad = g2.createRadialGradient(64, 64, 0, 64, 64, 64);
    grad.addColorStop(0, "#0d2a66"); grad.addColorStop(0.5, "#06163a"); grad.addColorStop(1, "#000");
    g2.fillStyle = grad; g2.fillRect(0, 0, 128, 128);
    const tex = new THREE.CanvasTexture(c);
    tex.colorSpace = THREE.SRGBColorSpace;
    this.haze = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, ...additive }));
    this.haze.scale.set(26, 30, 1);
    this.haze.position.set(0, -0.5, -2);
    this.group.add(this.haze, this.dots);
    this.traces = this.buildTraces(uniforms, additive);
    this.count = n;
  }

  // Дорожки «микросхемы»: от силуэта головы в стороны, с одним изломом и площадкой на конце
  buildTraces(uniforms, additive) {
    const pts = [], dist = [], total = [], seed = [], pad = [];
    for (const side of [-1, 1]) {
      for (let k = 0; k < 26; k++) {
        const y0 = -10 + k * 0.82 + (Math.random() - 0.5) * 0.3;
        const halfW = 7.6 * Math.sqrt(Math.max(0.05, 1 - (y0 / 12) ** 2));
        const x0 = side * (halfW + 0.4 + Math.random() * 1.5);
        const len = 10 + Math.random() * 22;
        const jogAt = 2 + Math.random() * (len - 4), jog = (Math.random() < 0.5 ? -1 : 1) * 0.82 * (Math.random() < 0.6 ? 1 : 0);
        const s0 = Math.random();
        let d = 0, x = x0, y = y0;
        while (d < len) {
          const inJog = d >= jogAt && d < jogAt + Math.abs(jog) * 1.0;
          pts.push(x, y, -3.5);
          dist.push(d); total.push(len); seed.push(s0); pad.push(0);
          const step = 0.22;
          x += side * step * (inJog ? 0.7 : 1);
          if (inJog) y += Math.sign(jog) * step * 0.7;
          d += step;
        }
        pad[pad.length - 1] = 1;
      }
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(pts, 3));
    g.setAttribute("dist", new THREE.Float32BufferAttribute(dist, 1));
    g.setAttribute("total", new THREE.Float32BufferAttribute(total, 1));
    g.setAttribute("seed", new THREE.Float32BufferAttribute(seed, 1));
    g.setAttribute("pad", new THREE.Float32BufferAttribute(pad, 1));
    const u = { uTime: uniforms.uTime, uPixelRatio: uniforms.uPixelRatio, uGlow: uniforms.uGlow, uColor: { value: BLUE } };
    const dots = new THREE.Points(g, new THREE.ShaderMaterial({ uniforms: u, vertexShader: traceVertex, fragmentShader: traceFragment, ...additive }));
    dots.frustumCulled = false;
    // тонкая линия под точками: соседние точки одной дорожки соединены отрезками
    const idx = [];
    for (let i = 0; i + 1 < dist.length; i++) if (dist[i + 1] > dist[i]) idx.push(i, i + 1);
    const lg = new THREE.BufferGeometry();
    lg.setAttribute("position", g.getAttribute("position"));
    lg.setIndex(idx);
    const line = new THREE.LineSegments(lg, new THREE.LineBasicMaterial({ color: new THREE.Color("#123f9c"), ...additive, opacity: 0.55 }));
    line.frustumCulled = false;
    const traces = new THREE.Group();
    traces.add(line, dots);
    return traces;
  }

  // pos — текущие позиции вершин сетки (с морфами); пунктир следует за ними
  update(pos) {
    const I = this.I, J = this.J, A = this.A, out = this.pos;
    for (let k = 0; k < this.count; k++) {
      const i = I[k] * 3, j = J[k] * 3, a = A[k], b = 1 - a;
      out[k * 3] = pos[i] * b + pos[j] * a;
      out[k * 3 + 1] = pos[i + 1] * b + pos[j + 1] * a;
      out[k * 3 + 2] = pos[i + 2] * b + pos[j + 2] * a;
    }
    this.attr.needsUpdate = true;
  }
}
