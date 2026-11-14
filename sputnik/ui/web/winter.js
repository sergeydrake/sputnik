// Новогодний фон: северное сияние, звёзды, три слоя снега с ветром и русская зимняя деревня внизу кадра
// (лес, холмы, избы с тёплыми окнами и дымом, ёлка со звездой). Летающих саней и оленей нет.
// Всё рисуется в координатах экрана: s = (x · aspect, y), обе от -1 до 1 по высоте, — поэтому фон
// одинаков у всех обликов и не зависит от расстояния камеры.
// Силуэты — в сцене лица (рисуются первыми, лицо перед ними), сияние, звёзды, дым и снег — в сцене неба,
// после свечения (bloom): на мелких точках оно даёт квадратные ореолы.
import * as THREE from "three";

const ADDITIVE = { transparent: true, depthWrite: false, depthTest: false, blending: THREE.AdditiveBlending };
const STRIP = 0.72; // высота полосы с деревней в единицах s (≈36 % высоты окна; низ — сугробы под строкой ввода)
const PANORAMA = 7; // ширина картинки деревни в высотах полосы
const WIDTH = STRIP * PANORAMA; // ширина картинки в единицах s

const quadVertex = `
  varying vec2 vUv;
  void main() { vUv = uv; gl_Position = vec4(position.xy, 0.9999, 1.0); }`;

const noiseGlsl = `
  float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
  float noise(vec2 p) {
    vec2 i = floor(p), f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    return mix(mix(hash(i), hash(i + vec2(1, 0)), u.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), u.x), u.y);
  }
  float fbm(vec2 p) {
    float v = 0.0, a = 0.5;
    for (int i = 0; i < 4; i++) { v += a * noise(p); p = p * 2.03 + vec2(1.7, 9.2); a *= 0.5; }
    return v;
  }`;

// Северное сияние: две медленные ленты-занавеси. Нижний край ленты яркий и зелёный, вверх лучи
// бледнеют и уходят в бирюзу и фиолет. У лица сияние тише, чтобы не спорить с ним.
const auroraFragment = `
  uniform float uTime, uAspect, uLevel;
  varying vec2 vUv;
  ${noiseGlsl}
  vec3 band(vec2 s, float base, float amp, float speed, float seed) {
    float t = uTime * speed;
    // нижний край ленты извивается; местами лента гаснет — получаются отдельные занавеси
    float edge = base + amp * (fbm(vec2(s.x * 0.8 + seed, t)) - 0.5)
      + 0.16 * sin(s.x * 2.2 + t * 4.0 + seed) + 0.07 * sin(s.x * 5.3 - t * 6.0 + seed * 2.0); // складки занавеси
    float d = s.y - edge;                       // над нижним краем ленты — положительно
    if (d < -0.04) return vec3(0.0);
    float curtain = 0.08 + 0.92 * smoothstep(0.35, 0.62, fbm(vec2(s.x * 0.6 - t * 0.7, seed)));
    float rays = 0.35 + 0.65 * pow(fbm(vec2(s.x * 14.0 + seed * 3.0, t * 5.0)), 1.5);   // вертикальные лучи
    float body = smoothstep(-0.06, 0.03, d) * exp(-d * 3.5) * rays * curtain; // не «patch»: это зарезервированное слово GLSL, шейдер не собирался
    vec3 green = vec3(0.10, 0.85, 0.48), teal = vec3(0.08, 0.55, 0.75), violet = vec3(0.42, 0.18, 0.62);
    vec3 col = mix(green, teal, smoothstep(0.05, 0.3, d));
    col = mix(col, violet, smoothstep(0.25, 0.6, d));
    return col * body;
  }
  void main() {
    vec2 s = vec2((vUv.x - 0.5) * 2.0 * uAspect, (vUv.y - 0.5) * 2.0);
    vec3 c = band(s, 0.48, 0.45, 0.010, 0.0) * 0.8 + band(s, 0.22, 0.35, 0.014, 7.3) * 0.45;
    // у самого лица тише; к горизонту сияние гаснет и за деревню не опускается
    float face = 0.45 + 0.55 * smoothstep(0.2, 0.75, length(vec2(s.x * 0.85, s.y - 0.05)));
    float horizon = smoothstep(-0.4, 0.05, s.y);
    // едва заметный отсвет неба над лесом
    vec3 glow = vec3(0.015, 0.025, 0.05) * exp(-max(s.y + 0.3, 0.0) * 5.0);
    gl_FragColor = vec4((c * face * horizon * 0.5 + glow) * uLevel, 1.0);
  }`;

// Деревня: картинка-панорама из canvas, повторяется по ширине; лёгкий параллакс от поворота головы
const groundFragment = `
  uniform sampler2D uMap;
  uniform float uAspect, uLevel, uShift;
  varying vec2 vUv;
  void main() {
    vec2 s = vec2((vUv.x - 0.5) * 2.0 * uAspect, (vUv.y - 0.5) * 2.0);
    float v = (s.y + 1.0) / ${STRIP.toFixed(3)};
    if (v > 1.0) discard;
    vec4 tex = texture2D(uMap, vec2(s.x / ${WIDTH.toFixed(3)} + 0.5 + uShift, v));
    gl_FragColor = vec4(tex.rgb * (0.55 + 0.45 * uLevel), tex.a * min(1.0, uLevel * 1.5));
  }`;

// Точки в координатах экрана: звёзды, снег, дым. Положение считается в шейдере по времени.
const snowVertex = `
  attribute vec4 seed;            // x — место по ширине, y — фаза падения, z — скорость, w — размер/яркость
  uniform float uTime, uAspect, uPixel, uFall, uDrift, uSway, uSize, uShift, uLevel;
  varying float vAlpha;
  void main() {
    float span = uAspect + 0.15;
    float y = 1.1 - mod(seed.y * 2.2 + uTime * uFall * (0.7 + 0.6 * seed.z), 2.2);
    float x = seed.x * 2.0 * span + uDrift * (0.7 + 0.6 * seed.z) + uShift
      + uSway * sin(uTime * (0.6 + seed.z) + seed.y * 40.0);
    x = mod(x + span, 2.0 * span) - span;
    vAlpha = (0.45 + 0.55 * seed.w) * uLevel;
    gl_PointSize = uSize * (0.6 + 0.8 * seed.w) * uPixel;
    gl_Position = vec4(x / uAspect, y, 0.0, 1.0);
  }`;

const softFragment = `
  uniform vec3 uColor;
  varying float vAlpha;
  void main() {
    float r = length(gl_PointCoord - 0.5);
    float a = smoothstep(0.5, 0.1, r) * vAlpha;
    gl_FragColor = vec4(uColor * a, a);
  }`;

const starVertex = `
  attribute vec3 seed;            // x, y на экране, z — яркость
  uniform float uTime, uAspect, uPixel, uLevel, uShift;
  varying float vAlpha;
  void main() {
    float x = mod(seed.x * 2.0 * (uAspect + 0.1) + uShift + uAspect + 0.1, 2.0 * (uAspect + 0.1)) - uAspect - 0.1;
    vAlpha = seed.z * (0.6 + 0.4 * sin(uTime * (0.5 + seed.z * 2.0) + seed.x * 90.0)) * uLevel;
    gl_PointSize = (1.6 + 2.2 * seed.z * seed.z) * uPixel;
    gl_Position = vec4(x / uAspect, seed.y, 0.0, 1.0);
  }`;

// Дым из труб: клубы поднимаются, расплываются и тают; положение трубы — из картинки деревни
const smokeVertex = `
  attribute vec3 seed;            // x, y трубы в единицах s (без параллакса), z — фаза
  uniform float uTime, uAspect, uPixel, uLevel, uShift, uWind;
  varying float vAlpha;
  void main() {
    float p = fract(uTime * 0.07 + seed.z);
    float x = seed.x - uShift * ${WIDTH.toFixed(3)} + p * (0.05 + uWind * 0.6) + 0.015 * sin(p * 9.0 + seed.z * 20.0);
    x = mod(x + uAspect + 0.2, ${WIDTH.toFixed(3)}) - uAspect - 0.2;
    float y = seed.y + p * 0.32;
    vAlpha = smoothstep(0.0, 0.12, p) * (1.0 - p) * 0.3 * uLevel;
    gl_PointSize = (6.0 + 34.0 * p) * uPixel;
    gl_Position = vec4(x / uAspect, y, 0.0, 1.0);
  }`;

// Лампочки гирлянд и звезда на ёлке. seed: x, y трубы в единицах s, z — цвет (0–4, 5 — звезда), w — фаза
const lightVertex = `
  attribute vec4 seed;
  uniform float uTime, uAspect, uPixel, uLevel, uShift, uStar;
  varying vec3 vColor;
  varying float vAlpha;
  void main() {
    float x = seed.x - uShift * ${WIDTH.toFixed(3)};
    x = mod(x + uAspect + 0.3, ${WIDTH.toFixed(3)}) - uAspect - 0.3;
    vec3 pal[6];
    pal[0] = vec3(1.0, 0.25, 0.25); pal[1] = vec3(1.0, 0.8, 0.25); pal[2] = vec3(0.3, 1.0, 0.45);
    pal[3] = vec3(0.35, 0.6, 1.0); pal[4] = vec3(1.0, 0.45, 0.85); pal[5] = vec3(1.0, 0.82, 0.42);
    vColor = pal[int(seed.z + 0.5)];
    // мигание: плавное, у каждой лампочки свой темп; звезда лишь слегка «дышит»
    float blink = uStar > 0.5 ? 0.85 + 0.15 * sin(uTime * 1.3)
      : 0.35 + 0.65 * smoothstep(-0.3, 0.6, sin(uTime * (0.8 + seed.w * 1.6) + seed.w * 40.0));
    vAlpha = blink * (0.4 + 0.6 * uLevel);
    gl_PointSize = (uStar > 0.5 ? 84.0 : 11.0) * uPixel;
    gl_Position = vec4(x / uAspect, seed.y, 0.0, 1.0);
  }`;

const lightFragment = `
  uniform float uStar;
  varying vec3 vColor;
  varying float vAlpha;
  void main() {
    vec2 q = gl_PointCoord - 0.5;
    float r = length(q);
    float a;
    if (uStar > 0.5) {
      // пятиконечная звезда с ореолом
      float ang = atan(q.x, -q.y);
      float k = cos(5.0 * ang) * 0.5 + 0.5;
      float edge = mix(0.075, 0.17, pow(k, 3.0));
      float body = smoothstep(edge + 0.012, edge - 0.012, r);
      float halo = exp(-r * 8.0) * 1.1 * smoothstep(0.5, 0.25, r); // ореол гаснет к краю точки — без квадрата
      vec3 c = mix(vColor, vec3(1.0, 0.97, 0.85), smoothstep(0.08, 0.0, r)) * body + vColor * halo;
      gl_FragColor = vec4(c * vAlpha, 1.0);
      return;
    }
    a = smoothstep(0.5, 0.0, r);
    vec3 c = vColor * (a * a * 0.8) + vec3(1.0) * smoothstep(0.12, 0.0, r) * 0.7;
    gl_FragColor = vec4(c * vAlpha, 1.0);
  }`;

// --- картинка деревни ---

function rng(seed) { // повторяемый случайный ряд: деревня одна и та же при каждом запуске
  return () => ((seed = (seed * 16807) % 2147483647) - 1) / 2147483646;
}

function drawVillage() {
  const W = 4096, H = 512, c = document.createElement("canvas");
  c.width = W; c.height = H;
  const g = c.getContext("2d");
  const rand = rng(20261231);
  const chimneys = [];
  const bulbs = []; // лампочки гирлянд: u, v картинки, цвет, фаза мигания
  const toUV = (x, y) => [x / W, (H - y) / H];
  // гирлянда по ломаной: провод рисуется на картинке, лампочки — точками поверх (светятся и мигают)
  const garland = (pts, step, sag = 0) => {
    g.strokeStyle = "rgba(10,14,26,0.9)"; g.lineWidth = 1.5;
    g.beginPath(); pts.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y))); g.stroke();
    for (let i = 1; i < pts.length; i++) {
      const [x0, y0] = pts[i - 1], [x1, y1] = pts[i];
      const n = Math.max(1, Math.round(Math.hypot(x1 - x0, y1 - y0) / step));
      for (let k = i > 1 ? 1 : 0; k <= n; k++) {
        const f = k / n;
        bulbs.push(...toUV(x0 + (x1 - x0) * f, y0 + (y1 - y0) * f + sag * 4 * f * (1 - f)), bulbs.length / 4 % 5, rand());
      }
    }
  };
  const NIGHT = "#08101F", FAR = "#14223F", MID = "#0D1830", SNOW = "#3A4D74", SNOW_LIT = "#5B71A0";

  // плавная линия по ширине, бесшовная по краям (картинка повторяется)
  const ridge = (base, amp, waves) => (x) => base + waves.reduce((s, [k, ph, a]) => s + a * Math.sin((x / W) * Math.PI * 2 * k + ph), 0) * amp;
  const fill = (fn, color, top = 0) => {
    g.fillStyle = color;
    g.beginPath(); g.moveTo(0, H);
    for (let x = 0; x <= W; x += 8) g.lineTo(x, fn(x) - top);
    g.lineTo(W, H); g.closePath(); g.fill();
  };
  const fir = (x, y, h, color, snow) => {
    const w = h * 0.42, tiers = 4;
    g.fillStyle = color;
    g.fillRect(x - h * 0.03, y - h * 0.12, h * 0.06, h * 0.12);
    for (let i = 0; i < tiers; i++) {
      const top = y - h + (i * h * 0.8) / tiers, bot = y - h * 0.12 - ((tiers - 1 - i) * h * 0.1);
      const half = (w * (i + 1.4)) / (tiers + 0.4);
      g.beginPath(); g.moveTo(x, top); g.lineTo(x - half, bot); g.lineTo(x + half, bot); g.closePath(); g.fill();
      if (snow) { // снег на лапах — светлая кромка по нижнему краю яруса
        g.strokeStyle = snow; g.lineWidth = Math.max(1, h * 0.025);
        g.beginPath(); g.moveTo(x - half * 0.9, bot - h * 0.01); g.quadraticCurveTo(x, bot - h * 0.07, x + half * 0.9, bot - h * 0.01); g.stroke();
      }
    }
  };

  // дальние холмы с лесом
  const far = ridge(150, 30, [[2, 0.4, 1], [5, 1.3, 0.5], [9, 2.1, 0.25]]);
  fill(far, FAR);
  g.strokeStyle = "rgba(120,150,210,0.18)"; g.lineWidth = 2;
  g.beginPath(); for (let x = 0; x <= W; x += 8) g.lineTo(x, far(x)); g.stroke();
  for (let x = 0; x < W; x += 9 + rand() * 14) fir(x, far(x) + 6, 30 + rand() * 36, FAR, null);

  // ближний лес полосами между деревнями
  const near = ridge(260, 16, [[3, 2.0, 1], [7, 0.3, 0.6]]);
  fill(near, MID);
  for (let x = 0; x < W; x += 16 + rand() * 26) {
    const u = x / W;
    const village = [[0.27, 0.36], [0.62, 0.69], [0.73, 0.82], [0.08, 0.16], [0.88, 0.94]].some(([a, b]) => u > a && u < b);
    const middle = u > 0.42 && u < 0.58; // за лицом — пониже, чтобы не торчало из-за головы
    if (village) continue;
    fir(x, near(x) + 4, (middle ? 46 : 80) + rand() * (middle ? 24 : 70), MID, "rgba(110,135,190,0.35)");
  }

  // изба: сруб, крутая крыша со снегом, наличники, тёплые окна, труба
  const izba = (x, y, s) => {
    const w = 120 * s, h = 70 * s, roof = 62 * s;
    g.fillStyle = NIGHT;
    g.fillRect(x - w / 2, y - h, w, h);
    g.beginPath(); g.moveTo(x - w / 2 - 12 * s, y - h); g.lineTo(x, y - h - roof); g.lineTo(x + w / 2 + 12 * s, y - h); g.closePath(); g.fill();
    g.strokeStyle = SNOW_LIT; g.lineWidth = 5 * s; g.lineCap = "round";
    g.beginPath(); g.moveTo(x - w / 2 - 10 * s, y - h + 2 * s); g.lineTo(x, y - h - roof + 3 * s); g.lineTo(x + w / 2 + 10 * s, y - h + 2 * s); g.stroke();
    // труба
    const cx = x + w * 0.22, top = y - h - roof * 0.62;
    g.fillStyle = NIGHT; g.fillRect(cx - 7 * s, top - 22 * s, 14 * s, 30 * s);
    g.fillStyle = SNOW_LIT; g.fillRect(cx - 8 * s, top - 24 * s, 16 * s, 4 * s);
    chimneys.push([cx / W, (H - (top - 26 * s)) / H]);
    // окна с наличниками
    for (const wx of [-0.22, 0.22]) {
      const ox = x + wx * w, oy = y - h * 0.62, ww = 20 * s, wh = 26 * s;
      g.save(); g.shadowColor = "#FFB45A"; g.shadowBlur = 24 * s;
      g.fillStyle = "#F2A04A"; g.fillRect(ox - ww / 2, oy - wh / 2, ww, wh); g.restore();
      g.fillStyle = "#FFD08A"; g.fillRect(ox - ww / 2 + 3 * s, oy - wh / 2 + 3 * s, ww - 6 * s, wh - 6 * s);
      g.fillStyle = NIGHT; g.fillRect(ox - 1.5 * s, oy - wh / 2, 3 * s, wh); g.fillRect(ox - ww / 2, oy - 1.5 * s, ww, 3 * s);
      g.fillStyle = "#1B2A4A"; // наличник: «кокошник» сверху и подзор снизу
      g.beginPath(); g.moveTo(ox - ww / 2 - 5 * s, oy - wh / 2 - 2 * s); g.lineTo(ox, oy - wh / 2 - 13 * s); g.lineTo(ox + ww / 2 + 5 * s, oy - wh / 2 - 2 * s); g.closePath(); g.fill();
      g.fillRect(ox - ww / 2 - 5 * s, oy + wh / 2, ww + 10 * s, 4 * s);
    }
    // гирлянда под кромкой крыши
    garland([[x - w / 2 - 6 * s, y - h + 7 * s], [x, y - h - roof + 12 * s], [x + w / 2 + 6 * s, y - h + 7 * s]], 15 * s);
    // окошко на фронтоне
    g.fillStyle = "#C9803A"; g.beginPath(); g.arc(x, y - h - roof * 0.38, 6 * s, 0, Math.PI * 2); g.fill();
  };
  const fence = (x0, x1, y, s) => {
    g.strokeStyle = NIGHT; g.lineWidth = 4 * s;
    for (let x = x0; x <= x1; x += 14 * s) { g.beginPath(); g.moveTo(x, y); g.lineTo(x, y - 26 * s); g.stroke(); }
    g.beginPath(); g.moveTo(x0, y - 18 * s); g.lineTo(x1, y - 18 * s); g.stroke();
  };
  const ground = ridge(340, 8, [[4, 0.7, 1], [11, 2.2, 0.4]]);
  const houses = [[0.10, 1.3], [0.15, 1.05], [0.285, 1.5], [0.34, 1.2], [0.645, 1.35], [0.765, 1.5], [0.815, 1.15], [0.905, 1.3]];
  for (const [u, s] of houses) izba(u * W, ground(u * W) + 4, s);
  fence(0.285 * W + 100, 0.285 * W + 210, ground(0.30 * W) + 8, 1.3);
  fence(0.765 * W - 220, 0.765 * W - 110, ground(0.77 * W) + 8, 1.3);

  // большая ёлка со звездой между деревнями справа
  const tx = 0.705 * W, ty = ground(tx) + 6;
  fir(tx, ty, 300, "#0A1428", "rgba(150,175,225,0.45)");
  // гирлянда на ёлке — провисающие нити по ярусам; звезда — отдельной точкой поверх (свечение не обрезается)
  for (let i = 0; i < 4; i++) {
    const h = 300, bot = ty - h * 0.12 - (3 - i) * h * 0.1, half = (h * 0.42 * (i + 1.4)) / 4.4;
    garland([[tx - half * 0.8, bot - h * 0.06], [tx + half * 0.8, bot - h * 0.1]], 13, 10);
  }
  const star = toUV(tx, ty - 296); // на самой верхушке: тонкий кончик ёлки на тёмном небе не виден

  // снег на переднем плане: сугробы с подсвеченным луной краем
  fill(ground, SNOW);
  const front = ridge(400, 12, [[3, 1.1, 1], [8, 0.2, 0.5], [17, 1.9, 0.2]]);
  const grad = g.createLinearGradient(0, 330, 0, H);
  grad.addColorStop(0, "#2E3F63"); grad.addColorStop(1, "#1A2643");
  fill(front, grad);
  g.strokeStyle = "rgba(160,185,235,0.35)"; g.lineWidth = 2.5;
  g.beginPath(); for (let x = 0; x <= W; x += 8) g.lineTo(x, ground(x)); g.stroke();

  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.wrapS = THREE.RepeatWrapping;
  tex.anisotropy = 4;
  return { tex, chimneys, bulbs, star };
}

export class Winter {
  constructor(skyScene, groundScene, pixelRatio, overlay = skyScene) {
    this.pixelRatio = pixelRatio;
    this.wind = 0;          // 0…1: игра «Вьюга» раздувает метель громкостью
    this.gust = 0;
    this.drift = [0, 0, 0];
    this.root = new THREE.Group();
    skyScene.add(this.root);
    this.common = { uTime: { value: 0 }, uAspect: { value: 1 }, uLevel: { value: 1 }, uPixel: { value: 1 }, uShift: { value: 0 } };

    this.aurora = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), new THREE.ShaderMaterial({
      uniforms: this.common, vertexShader: quadVertex, fragmentShader: auroraFragment, ...ADDITIVE }));
    this.aurora.frustumCulled = false;
    this.aurora.renderOrder = -10;
    this.root.add(this.aurora);

    // звёзды — только над горизонтом, иначе просвечивали бы сквозь лес
    const ns = 260, sseed = new Float32Array(ns * 3);
    for (let i = 0; i < ns; i++) sseed.set([Math.random() - 0.5, -0.25 + Math.pow(Math.random(), 0.8) * 1.25, 0.25 + Math.pow(Math.random(), 3) * 0.75], i * 3);
    this.stars = this.points(sseed, 3, starVertex, "#DCE6FF", this.common, -9);

    // деревня — в сцене лица, первой
    const { tex, chimneys, bulbs, star } = drawVillage();
    this.groundUniforms = { ...this.common, uMap: { value: tex } };
    this.ground = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), new THREE.ShaderMaterial({
      uniforms: this.groundUniforms, vertexShader: quadVertex, fragmentShader: groundFragment,
      // «непрозрачный» список рисуется первым (по renderOrder) — подставка шара и снеговик встают перед деревней;
      // смешивание по альфе задаём вручную, иначе three отключает его у непрозрачных
      transparent: false, depthWrite: false, depthTest: false, blending: THREE.CustomBlending,
      blendSrc: THREE.SrcAlphaFactor, blendDst: THREE.OneMinusSrcAlphaFactor }));
    this.ground.frustumCulled = false;
    this.ground.renderOrder = -100;
    groundScene.add(this.ground);

    // дым: по 6 клубов на трубу
    const puffs = [];
    for (const [u, v] of chimneys) for (let k = 0; k < 6; k++) puffs.push((u - 0.5) * WIDTH, -1 + v * STRIP, k / 6);
    this.smokeUniforms = { ...this.common, uWind: { value: 0 } };
    this.smoke = this.points(Float32Array.from(puffs), 3, smokeVertex, "#9AA8C8", this.smokeUniforms, -7);

    // гирлянды: разноцветные лампочки мигают каждая в своём ритме; звезда на ёлке — крупная, с мягким свечением
    const lights = [];
    for (let i = 0; i < bulbs.length; i += 4) lights.push((bulbs[i] - 0.5) * WIDTH, -1 + bulbs[i + 1] * STRIP, bulbs[i + 2], bulbs[i + 3]);
    this.lights = this.points(Float32Array.from(lights), 4, lightVertex, "#FFFFFF", { ...this.common, uStar: { value: 0 } }, -6, lightFragment);
    this.star = this.points(Float32Array.from([(star[0] - 0.5) * WIDTH, -1 + star[1] * STRIP, 5, 0]), 4, lightVertex, "#FFFFFF",
      { ...this.common, uStar: { value: 1 } }, -6, lightFragment);
    this.overlayRoot = new THREE.Group();
    this.overlayRoot.add(this.lights, this.star); // из root переезжают в отдельную сцену поверх всего
    overlay.add(this.overlayRoot);

    // снег: дальний — мелкий и медленный, ближний — крупный и редкий
    this.snow = [
      { n: 520, fall: 0.07, size: 2.2, sway: 0.012, k: 0.5, color: "#AFC0E0", parallax: 0.1 },
      { n: 240, fall: 0.12, size: 3.6, sway: 0.02, k: 0.8, color: "#D4DEF2", parallax: 0.25 },
      { n: 60, fall: 0.2, size: 7.0, sway: 0.035, k: 1.2, color: "#EEF3FF", parallax: 0.5 },
    ].map((layer) => {
      const seed = new Float32Array(layer.n * 4);
      for (let i = 0; i < layer.n; i++) seed.set([Math.random() - 0.5, Math.random(), Math.random(), Math.random()], i * 4);
      const u = { ...this.common, uFall: { value: layer.fall }, uDrift: { value: 0 }, uSway: { value: layer.sway },
        uSize: { value: layer.size }, uShift: { value: 0 } };
      return { ...layer, u, points: this.points(seed, 4, snowVertex, layer.color, u, -5) };
    });
  }

  points(seed, size, vertexShader, color, uniforms, order, fragmentShader = softFragment) {
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(new Float32Array((seed.length / size) * 3), 3));
    g.setAttribute("seed", new THREE.BufferAttribute(seed, size));
    const p = new THREE.Points(g, new THREE.ShaderMaterial({
      uniforms: { ...uniforms, uColor: { value: new THREE.Color(color) } }, vertexShader, fragmentShader, ...ADDITIVE }));
    p.frustumCulled = false;
    p.renderOrder = order;
    this.root.add(p);
    return p;
  }

  setVisible(on) { this.root.visible = this.ground.visible = this.overlayRoot.visible = on; }

  resize(aspect, height) {
    this.common.uAspect.value = aspect;
    this.common.uPixel.value = Math.max(0.6, height / 800) * this.pixelRatio;
  }

  update(t, dt, head, level) {
    const c = this.common;
    c.uTime.value = t;
    c.uLevel.value = level;
    c.uShift.value = -head.rotation.y * 0.05; // чуть-чуть: деревня далеко
    // ветер: спокойный фон с редкими порывами + метель из игры
    this.gust += ((0.5 + 0.5 * Math.sin(t * 0.13) * Math.sin(t * 0.31 + 1)) - this.gust) * (1 - Math.exp(-0.5 * dt));
    const wind = 0.02 + 0.05 * this.gust + 1.6 * this.wind;
    this.smokeUniforms.uWind.value = wind;
    this.snow.forEach((l, i) => {
      this.drift[i] += wind * l.k * dt;
      l.u.uDrift.value = this.drift[i];
      l.u.uFall.value = l.fall * (1 + 2.5 * this.wind);
      l.u.uSway.value = l.sway * (1 + 3 * this.wind);
      l.u.uShift.value = -head.rotation.y * l.parallax;
    });
  }
}
