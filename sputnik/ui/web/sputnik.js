// Облик «Спутник»: первый искусственный спутник Земли (1957) — полированный металлический шар со швом
// и четырьмя антеннами, отведёнными назад. Глаза, рот, выражения и покачивание — как у «Планеты» (orb.js):
// этот облик наследует OrbFace и заменяет только тело.
import * as THREE from "three";
import { OrbFace } from "./orb.js";

const R = 11; // радиус шара — как у «Планеты», чтобы глаза и рот стояли на поверхности

// Окружение для отражений: тёмный космос, мягкое «солнце» сверху слева, голубой отсвет Земли снизу справа
// (тёплый свет снизу не ставим: его блик под ртом читался как вторая улыбка).
// Полированный металл отражает его, поэтому шар в основном тёмный, с бликами и светлым краем, — и золотые
// глаза на нём хорошо видны.
function spaceEnvironment(renderer) {
  const scene = new THREE.Scene();
  const dome = new THREE.Mesh(new THREE.SphereGeometry(50, 48, 24), new THREE.ShaderMaterial({
    side: THREE.BackSide,
    vertexShader: "varying vec3 vDir; void main() { vDir = normalize(position); gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }",
    fragmentShader: `
      varying vec3 vDir;
      void main() {
        float up = vDir.y;
        vec3 space = mix(vec3(0.03, 0.04, 0.08), vec3(0.13, 0.16, 0.26), smoothstep(-0.3, 0.9, up));
        vec3 earth = vec3(0.10, 0.28, 0.55) * smoothstep(0.1, -0.9, up) * smoothstep(-0.6, 0.8, vDir.x);
        gl_FragColor = vec4(space + earth, 1.0);
      }`,
  }));
  scene.add(dome);
  const light = (color, intensity, w, h, pos) => {
    const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ color: new THREE.Color(color).multiplyScalar(intensity), side: THREE.DoubleSide }));
    m.position.set(...pos);
    m.lookAt(0, 0, 0);
    scene.add(m);
  };
  // солнце — круглое, с мягким краем, сверху слева: его блик ложится на «лоб», а не на глаз
  [[7, 1.2], [4.5, 3], [2.6, 9]].forEach(([r, k]) => {
    const sun = new THREE.Mesh(new THREE.SphereGeometry(r, 24, 12), new THREE.MeshBasicMaterial({
      color: new THREE.Color("#FFF1D6").multiplyScalar(k), transparent: true, opacity: 0.6, depthWrite: false }));
    sun.position.set(-30, 30, -27); // блик выше и левее левого глаза
    scene.add(sun);
  });
  light("#FFE0A8", 1.4, 34, 5, [8, 34, -12]); // полоса света сверху — блик по верху шара
  light("#8FD3FF", 1.5, 8, 44, [36, -2, -12]); // холодный контровой свет справа
  light("#C6CDE0", 0.5, 60, 60, [0, 0, -45]); // слабый свет сзади — металл не уходит в черноту по краю
  const pmrem = new THREE.PMREMGenerator(renderer);
  const env = pmrem.fromScene(scene, 0.02).texture;
  pmrem.dispose();
  return env;
}

export class SputnikFace extends OrbFace {
  constructor(canvas, head, opts = {}) {
    super(canvas, head, opts);
    this.ball.visible = this.ring.visible = this.core.visible = false; // тело «Планеты» не нужно
    // Звёзды у «Планеты» рисуются поверх сцены (её шар прозрачный). Шар спутника сплошной — небо рисуем
    // первым, сцену поверх него.
    const [scenePass, bloomPass, skyPass, overlayPass, outputPass] = this.composer.passes;
    skyPass.clear = true;
    scenePass.clear = false;
    scenePass.clearDepth = true;
    this.composer.passes = [skyPass, scenePass, bloomPass, overlayPass, outputPass];
    this.bloom.strength = 0.55;
    this.bloom.threshold = 0.55; // металл не должен светиться весь — только яркие блики и глаза

    const env = spaceEnvironment(this.renderer);
    const metal = new THREE.MeshPhysicalMaterial({
      color: "#DDE2EC", metalness: 1, roughness: 0.16, envMap: env, envMapIntensity: 1.25,
      clearcoat: 0.6, clearcoatRoughness: 0.08,
    });
    const dark = new THREE.MeshPhysicalMaterial({ color: "#9AA3B8", metalness: 1, roughness: 0.35, envMap: env });

    this.body = new THREE.Group();
    this.group.add(this.body);
    const sphere = new THREE.Mesh(new THREE.SphereGeometry(R, 96, 64), metal);
    sphere.renderOrder = -2;
    this.body.add(sphere);

    // антенны уходят назад-влево; шов — поперёк этой оси, ближе к антеннам (как у настоящего спутника)
    const axis = new THREE.Vector3(-1, -0.42, -0.9).normalize();
    const seamCenter = axis.clone().multiplyScalar(R * 0.3);
    const seam = new THREE.Mesh(new THREE.TorusGeometry(Math.sqrt(R * R - (R * 0.3) ** 2) + 0.05, 0.16, 12, 120), dark);
    seam.position.copy(seamCenter);
    seam.lookAt(seamCenter.clone().add(axis));
    seam.renderOrder = -1;
    this.body.add(seam);

    // четыре антенны: основания по кругу вокруг оси, сами — веером назад
    this.antennas = new THREE.Group();
    this.body.add(this.antennas);
    const side = new THREE.Vector3().crossVectors(axis, new THREE.Vector3(0, 1, 0)).normalize();
    const up = new THREE.Vector3().crossVectors(side, axis).normalize();
    const tipTex = (() => {
      const s = 64, c = document.createElement("canvas");
      c.width = c.height = s;
      const g = c.getContext("2d");
      const gr = g.createRadialGradient(s / 2, s / 2, 0, s / 2, s / 2, s / 2);
      gr.addColorStop(0, "#FFF4D6"); gr.addColorStop(0.3, "#E9C27A"); gr.addColorStop(1, "rgba(0,0,0,0)");
      g.fillStyle = gr; g.fillRect(0, 0, s, s);
      const t = new THREE.CanvasTexture(c);
      t.colorSpace = THREE.SRGBColorSpace;
      return t;
    })();
    this.tips = [];
    for (let i = 0; i < 4; i++) {
      const a = Math.PI / 4 + (i * Math.PI) / 2; // по диагоналям вокруг оси
      const radial = side.clone().multiplyScalar(Math.cos(a)).add(up.clone().multiplyScalar(Math.sin(a)));
      const base = axis.clone().multiplyScalar(R * 0.55).add(radial.clone().multiplyScalar(R * 0.83)).setLength(R * 0.99);
      const dir = axis.clone().add(radial.clone().multiplyScalar(0.36)).normalize();
      const length = R * (1.9 + (i % 2) * 0.3); // у настоящего — две пары разной длины
      const rod = new THREE.Mesh(new THREE.CylinderGeometry(0.11, 0.22, length, 12), metal);
      rod.position.copy(base.clone().add(dir.clone().multiplyScalar(length / 2)));
      rod.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), dir);
      const knob = new THREE.Mesh(new THREE.CylinderGeometry(0.42, 0.55, 1.1, 16), dark);
      knob.position.copy(base);
      knob.quaternion.copy(rod.quaternion);
      const tip = new THREE.Sprite(new THREE.SpriteMaterial({ map: tipTex, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending }));
      tip.position.copy(base.clone().add(dir.clone().multiplyScalar(length)));
      tip.scale.set(1.6, 1.6, 1);
      this.antennas.add(rod, knob, tip);
      this.tips.push({ sprite: tip, phase: i * 1.7 });
    }
    this.axis = axis;
    this.spinAngle = 0;

    // мягкий ореол вокруг шара, чтобы он не терялся на тёмном фоне
    const haloTex = (() => {
      const s = 128, c = document.createElement("canvas");
      c.width = c.height = s;
      const g = c.getContext("2d");
      const gr = g.createRadialGradient(s / 2, s / 2, s * 0.3, s / 2, s / 2, s / 2);
      gr.addColorStop(0, "rgba(120,160,230,0.35)"); gr.addColorStop(1, "rgba(0,0,0,0)");
      g.fillStyle = gr; g.fillRect(0, 0, s, s);
      return new THREE.CanvasTexture(c);
    })();
    this.halo = new THREE.Sprite(new THREE.SpriteMaterial({ map: haloTex, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending }));
    this.halo.scale.set(R * 3.2, R * 3.2, 1);
    this.halo.renderOrder = -3;
    this.group.add(this.halo);

    // глаза и рот рисуются поверх металла
    for (const e of this.eyes) e.pill.renderOrder = e.arc.renderOrder = 5;
    this.mouthLine.renderOrder = this.mouthGlow.renderOrder = 5;
  }

  update(t, dt, { ease, glow, mouth, spin }) {
    // появление: шар вырастает из точки (у «Планеты» — слетаются частицы)
    this.body.scale.setScalar(Math.max(0.001, ease));
    this.halo.material.opacity = 0.55 * ease * Math.min(1.2, glow);
    // думает — антенны медленно вращаются вокруг оси
    this.spinAngle += dt * (0.05 + 0.9 * spin);
    this.antennas.setRotationFromAxisAngle(this.axis, this.spinAngle);
    // говорит — кончики антенн мерцают в такт речи, как «бип-бип»
    for (const tip of this.tips) {
      tip.sprite.material.opacity = ease * (0.25 + 0.25 * Math.sin(t * 2 + tip.phase) ** 2 + 0.9 * mouth.open);
    }
  }
}
