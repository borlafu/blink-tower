// Pixel art for the landing page and the app, drawn in code so the cameras can
// really turn. docs/pixels.js and frontend/pixels.js must stay identical.
// Px is a small pixel buffer with ordered dithering. SPR holds the characters as
// text. camera() ray-marches the camera head at low resolution. scene() draws one
// clip. docs/site.js and frontend/pixel-art.js put them on the page.
const B4 = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5];
const cc = {};
const C = (h) =>
  cc[h] ??
  (cc[h] =
    ((255 << 24) |
      (parseInt(h.slice(5, 7), 16) << 16) |
      (parseInt(h.slice(3, 5), 16) << 8) |
      parseInt(h.slice(1, 3), 16)) >>>
    0);
const bay = (x, y) => (B4[(y & 3) * 4 + (x & 3)] + 0.5) / 16;
const clamp = (v, a = 0, b = 1) => (v < a ? a : v > b ? b : v);
const hash = (x, y) => {
  let n = Math.imul(x | 0, 374761393) + Math.imul(y | 0, 668265263);
  n = Math.imul(n ^ (n >>> 13), 1274126177);
  return ((n ^ (n >>> 16)) >>> 0) / 4294967296;
};
const noise = (x, y) => {
  const i = Math.floor(x),
    j = Math.floor(y),
    f = x - i,
    g = y - j,
    u = f * f * (3 - 2 * f),
    v = g * g * (3 - 2 * g);
  return (
    (hash(i, j) * (1 - u) + hash(i + 1, j) * u) * (1 - v) +
    (hash(i, j + 1) * (1 - u) + hash(i + 1, j + 1) * u) * v
  );
};
class Px {
  constructor(cv, w, h) {
    this.cv = cv;
    this.size(w, h);
  }
  size(w, h) {
    this.w = this.cv.width = w;
    this.h = this.cv.height = h;
    this.g = this.cv.getContext("2d");
    this.im = this.g.createImageData(w, h);
    this.b = new Uint32Array(this.im.data.buffer);
  }
  clear() {
    this.b.fill(0);
  }
  p(x, y, c) {
    x |= 0;
    y |= 0;
    if (x >= 0 && y >= 0 && x < this.w && y < this.h)
      this.b[y * this.w + x] = typeof c === "string" ? C(c) : c;
  }
  rect(x, y, w, h, c) {
    for (let j = 0; j < h; j++) for (let i = 0; i < w; i++) this.p(x + i, y + j, c);
  }
  ramp(x, y, cols, t) {
    const v = clamp(t) * (cols.length - 1),
      i = Math.floor(v);
    return cols[Math.min(cols.length - 1, i + (v - i > bay(x, y) ? 1 : 0))];
  }
  each(x0, y0, x1, y1, f) {
    x0 = Math.max(0, x0 | 0);
    y0 = Math.max(0, y0 | 0);
    x1 = Math.min(this.w, x1 | 0);
    y1 = Math.min(this.h, y1 | 0);
    for (let y = y0; y < y1; y++)
      for (let x = x0; x < x1; x++) {
        const c = f(x, y);
        if (c) this.b[y * this.w + x] = C(c);
      }
  }
  spr(s, x, y, flip, tint) {
    s.rows.forEach((r, j) => {
      for (let i = 0; i < r.length; i++) {
        const k = r[flip ? r.length - 1 - i : i];
        if (k !== "." && k !== " ") this.p(x + i, y + j, tint || s.pal[k]);
      }
    });
  }
  flush() {
    this.g.putImageData(this.im, 0, 0);
  }
}
const PAL = {
  k: "#17131c",
  d: "#2b2735",
  m: "#4a4558",
  g: "#8b8798",
  w: "#f4efe4",
  s: "#e0a37c",
  S: "#b87455",
  h: "#5a3423",
  b: "#2f5fb3",
  B: "#1f3f7d",
  y: "#f0b73f",
  n: "#b98146",
  N: "#87582d",
  r: "#d8402f",
  R: "#96261f",
  t: "#2c8f86",
  T: "#1c635f",
  c: "#a9dbe6",
  o: "#e8893a",
  O: "#b55f22",
};
const S = (t, pal) => ({
  rows: t
    .trim()
    .split("\n")
    .map((r) => r.trim()),
  pal: { ...PAL, ...pal },
});
const SPR = {
  stranger: S(`
....kkkk....
...kddddk...
..kddmmddk..
..kdkkkkdk..
..kdkSSkdk..
..kdkkkkdk..
...kddddk...
..kdmddmdk..
.kdmddddmdk.
.kdmddddmdk.
.kdmddddmdk.
.kdkddddkdk.
.kdkddddkdk.
.kSkmmmmkSk.
..kkddddkk..
...kddddk...
...kdkkdk...
...kdkkdk...
...kdkkdk...
..kkkkkkkk..`),
  courier: S(`
....kkkk......
...kbbbbk.....
..kbbbbbbk....
..kBBBBBBkk...
...ksssskk....
...kskskk.....
...kssssk.....
....kSSk......
..kkbbbbkk....
.kbbbybbbbk...
.kbbbbkkkkkkk.
.kbBbbknnynnk.
.kbBbbknnynnk.
.kskssknnynnk.
..kkBBkNNyNNk.
...kBBkkkkkkk.
...kBBBBk.....
...kBkkBk.....
...kBkkBk.....
..kkkkkkkk....`),
  ana: S(`
....kkkk....
...khhhhk...
..khhhhhhk..
..khsssshk..
..khksskhk..
..khsssshk..
..khhsshhk..
...kkSSkk...
..ktttttk...
.ktttttttkk.
.ktTttttTtk.
.ktTttttTtk.
.kskttttksk.
.kskttttksk.
..kkyyyykk..
...kBBBBk...
...kBkkBk...
...kBkkBk...
...kBkkBk...
..kkkkkkkk..`),
  cat: S(`
.k..k.........kk
kokkok.......kok
kooook.......kok
kykyok.......kok
kooookkkkkkkkok.
.kwwoooOooOoook.
..koooOooOoook..
..kooooooooook..
..kokkokkokkok..
..kok.kk.kokok..
..kkk....kkkkk..`),
  car: S(`
.......kkkkkkkkkk.........
......krrrrrrrrrrk........
.....krkccckcccckrk.......
....krkcccckccccckrk......
.kkkrrkcccckccccckrrkkkk..
krrrrrrrrrrrrrrrrrrrrrrrk.
kyrrrrrrrrkrrrrrrrrrrrrrrk
krrrrrrrrrrrrrrrrrrrrrrrrk
kRRkkkkRRRRRRRRRRRkkkkRRRk
kRkggggkRRRRRRRRRkggggkRkk
.kkgkkgkkkkkkkkkkkgkkgkk..
...kggk...........kggk....
....kk.............kk.....`),
  box: S(`
kkkkkkkkkk
knnnyynnnk
knnnyynnnk
kNNNyyNNNk
kNNNNNNNNk
kkkkkkkkkk`),
};
/* ---- camera head ----
   o: {look:[x,y], slit, t, ramp, dark, ring, lens, shadow} ; draws centred at cx,cy with radius r px */
function camera(px, cx, cy, r, o) {
  const L = Math.hypot(o.look[0], o.look[1], 1),
    f = [o.look[0] / L, -o.look[1] / L, -1 / L];
  let rx = [-f[2], 0, f[0]];
  const q = Math.hypot(...rx);
  rx = rx.map((v) => v / q);
  const up = [f[1] * rx[2] - f[2] * rx[1], f[2] * rx[0] - f[0] * rx[2], f[0] * rx[1] - f[1] * rx[0]];
  if (up[1] < 0) {
    up[0] *= -1;
    up[1] *= -1;
    up[2] *= -1;
  }
  const LR = o.slit ? 0.41 : 0.29,
    LZ = o.slit ? 0.33 : 0.42,
    RR = o.slit ? 0.45 : 0.39;
  const cap = (x, y, z, a, b, w) => {
    const d = [b[0] - a[0], b[1] - a[1], b[2] - a[2]],
      p = [x - a[0], y - a[1], z - a[2]];
    const h = clamp((p[0] * d[0] + p[1] * d[1] + p[2] * d[2]) / (d[0] ** 2 + d[1] ** 2 + d[2] ** 2));
    return Math.hypot(p[0] - d[0] * h, p[1] - d[1] * h, p[2] - d[2] * h) - w;
  };
  const arm = o.arm || [
    [0, 0, 0.3],
    [0, 1.02, 0.75],
    [0, 1.3, 0.85],
  ];
  let mat, lx, ly, lz;
  const sdf = (x, y, z) => {
    lx = x * rx[0] + y * rx[1] + z * rx[2];
    ly = x * up[0] + y * up[1] + z * up[2];
    lz = x * f[0] + y * f[1] + z * f[2];
    const rr = Math.hypot(lx, ly);
    let d = (Math.hypot(lx, ly, (lz + 0.05) * 0.62) - 0.64) * 0.85;
    d = Math.max(d, lz - 0.66);
    const cav = Math.max(rr - RR, 0.3 - lz);
    let m = 1;
    if (-cav > d) {
      d = -cav;
      m = 2;
    }
    const ring = Math.hypot(rr - RR - 0.05, lz - 0.65) - 0.05;
    if (ring < d) {
      d = ring;
      m = 5;
    }
    const lens = Math.hypot(lx, ly, lz - LZ) - LR;
    if (lens < d) {
      d = lens;
      m = 3;
    }
    const fin = Math.max(Math.abs(lx) - 0.05, Math.abs(ly - 0.6) - 0.1, Math.abs(lz + 0.15) - 0.34);
    if (fin < d) {
      d = fin;
      m = 5;
    }
    const a = Math.min(
      cap(x, y, z, arm[0], arm[1], 0.13),
      Math.hypot(x - arm[1][0], y - arm[1][1], z - arm[1][2]) - 0.2,
    );
    if (a < d) {
      d = a;
      m = 4;
    }
    if (!o.noPlate) {
      const P = arm[2],
        pl = Math.max(Math.abs(x - P[0]) - 0.42, Math.abs(y - P[1]) - 0.2, Math.abs(z - P[2]) - 0.1);
      if (pl < d) {
        d = pl;
        m = 6;
      }
    }
    mat = m;
    return d;
  };
  const X0 = Math.floor(-1.35 * r),
    X1 = Math.ceil(1.35 * r),
    Y0 = Math.floor(-1.6 * r),
    Y1 = Math.ceil((o.down || 1.1) * r),
    W = X1 - X0,
    H = Y1 - Y0;
  const M = new Uint8Array(W * H),
    D = new Float32Array(W * H),
    K = new Array(W * H);
  for (let j = 0; j < H; j++)
    for (let i = 0; i < W; i++) {
      const x = (i + X0 + 0.5) / r,
        y = -(j + Y0 + 0.5) / r;
      let z = -1.5,
        hit = 0;
      for (let k = 0; k < 44 && z < 1.4; k++) {
        const d = sdf(x, y, z);
        if (d < 0.008) {
          hit = 1;
          break;
        }
        z += d;
      }
      if (!hit) continue;
      const n = j * W + i,
        m = mat,
        a = lx,
        b = ly,
        c = lz;
      M[n] = m;
      D[n] = z;
      const X = i + X0 + cx,
        Y = j + Y0 + cy;
      if (m === 3) {
        const u = a / LR,
          v = b / LR,
          e = Math.hypot(u, v);
        if (o.slit) {
          const s = 0.2 * (1 - v * v) + 0.01,
            au = Math.abs(u);
          if (au < s && Math.abs(v) < 0.92) K[n] = "#0d0506";
          else {
            const h =
              1 - (au - s) * 1.05 - Math.abs(v) * 0.32 + (noise(u * 5 + 9, v * 5 + o.t * 2.4) - 0.5) * 0.55;
            K[n] = px.ramp(X, Y, o.lens, h);
          }
        } else
          K[n] =
            u < -0.25 && u > -0.55 && v > 0.3 && v < 0.6 ? "#fff3ea" : px.ramp(X, Y, o.lens, 1.12 - e * 1.15);
        continue;
      }
      const E = 0.02,
        d0 = sdf(x, y, z),
        nx = sdf(x + E, y, z) - d0,
        ny = sdf(x, y + E, z) - d0,
        nz = sdf(x, y, z + E) - d0,
        nl = Math.hypot(nx, ny, nz) || 1;
      let l = (nx * -0.5 + ny * 0.66 + nz * -0.56) / nl,
        t = 0.34 + 0.62 * l;
      if (m === 2) {
        K[n] = px.ramp(X, Y, o.dark, 0.15 + 0.25 * clamp(l) + (0.5 - Math.hypot(a, b)) * 0.9);
        continue;
      }
      if (m === 1 && Math.abs(c - 0.2) < 0.022) {
        K[n] = o.line;
        continue;
      }
      if (m === 1 && Math.abs(c + 0.42) < 0.02) {
        K[n] = o.line;
        continue;
      }
      K[n] = px.ramp(X, Y, m === 5 || m === 4 ? o.grey : o.ramp, t);
    }
  const at = (i, j) => (i < 0 || j < 0 || i >= W || j >= H ? 0 : M[j * W + i]);
  if (o.shadow) {
    const sx = Math.round(r * 0.28),
      sy = Math.round(r * 0.3);
    for (let j = 0; j < H + sy; j++)
      for (let i = 0; i < W + sx; i++)
        if (at(i - sx, j - sy) && !at(i, j)) px.p(i + X0 + cx, j + Y0 + cy, o.shadow);
  }
  for (let j = 0; j < H; j++)
    for (let i = 0; i < W; i++) {
      const n = j * W + i;
      if (!M[n]) continue;
      let e = !at(i - 1, j) || !at(i + 1, j) || !at(i, j - 1) || !at(i, j + 1);
      if (!e && i && j && i < W - 1 && j < H - 1)
        e =
          D[n + 1] - D[n] > 0.28 ||
          D[n - 1] - D[n] > 0.28 ||
          D[n + W] - D[n] > 0.28 ||
          D[n - W] - D[n] > 0.28;
      px.p(i + X0 + cx, j + Y0 + cy, e && M[n] !== 3 ? o.line : K[n]);
    }
}
const LENS = ["#2a0508", "#6b0d10", "#c81e1a", "#ff4a2e", "#ff9a62", "#fff0dc"];
const FIRE = ["#3a0a0c", "#7a1510", "#c5301a", "#f06a1e", "#ffb02e", "#ffe680", "#fffbe0"];
const WHITE = {
  ramp: ["#7d7a80", "#a5a2a5", "#c9c6c6", "#e6e4e1", "#f7f5f1", "#ffffff"],
  grey: ["#38363d", "#56535b", "#7a777e", "#a3a0a5", "#c9c6c8"],
  dark: ["#0c0b0f", "#17151b", "#26232b", "#3b3741"],
  line: "#232028",
};
const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
/* move `look` a step towards `goal`, without twisting the head too far */
function turn(look, goal) {
  const length = Math.hypot(...goal),
    scale = length > 1.25 ? 1.25 / length : 1;
  return look.map((v, i) => v + (goal[i] * scale - v) * (still ? 1 : 0.22));
}
/* run fn(t) at about fps while el is on screen; draws once for reduced motion */
function loop(el, fps, fn) {
  let on = true,
    last = 0;
  new IntersectionObserver((e) => (on = e[0].isIntersecting)).observe(el);
  fn(1);
  if (still) return;
  requestAnimationFrame(function k(n) {
    if (on && n - last > 1000 / fps) {
      last = n;
      fn(n / 1000);
    }
    requestAnimationFrame(k);
  });
}
/* draw every <canvas data-spr="cat"> */
function sprites() {
  document.querySelectorAll("canvas[data-spr]").forEach((c) => {
    const s = SPR[c.dataset.spr],
      p = new Px(
        c,
        s.rows.reduce((a, r) => Math.max(a, r.length), 0),
        s.rows.length,
      );
    p.spr(s, 0, 0);
    p.flush();
  });
}
/* one 72x42 clip: k is garden, door, hall, porch, drive or patio */
function scene(p, k, t) {
  const n = k === "garden",
    W = 72,
    sk = n ? ["#0b1a2c", "#16304a"] : k === "hall" ? ["#c98f62", "#dba678"] : ["#7cc4d4", "#bfe5e0"];
  p.each(0, 0, W, 42, (x, y) => p.ramp(x, y, sk, y / 32));
  const gnd = (a, b, y0 = 32) => p.each(0, y0, W, 42, (x, y) => p.ramp(x, y, [a, b], 0.3 + hash(x, y) * 0.5));
  const bush = (x, y, r, a, b) =>
    p.each(x - r, y - r, x + r + 1, y + r, (i, j) => {
      const d = Math.hypot(i - x, j - y) / r + (hash(i >> 1, j >> 1) - 0.5) * 0.3;
      return d < 1 ? p.ramp(i, j, [b, a], 0.9 - d + ((x - i) / r) * 0.4) : 0;
    });
  if (n) {
    for (let i = 0; i < 14; i++) p.p(hash(i, 1) * W, hash(i, 2) * 18, "#d6e4f0");
    p.each(52, 3, 64, 15, (x, y) => (Math.hypot(x - 58, y - 9) < 5 ? "#f4efe4" : 0));
    for (let x = 0; x < W; x += 6) {
      p.rect(x, 19, 5, 14, "#2b4358");
      p.rect(x + 4, 19, 1, 14, "#1a2c3e");
      p.rect(x + 1, 18, 3, 1, "#2b4358");
    }
    bush(8, 32, 9, "#1e5a50", "#0e2f33");
    bush(64, 33, 8, "#1e5a50", "#0e2f33");
    gnd("#123a38", "#1b4f46");
  }
  if (k === "door") {
    for (let y = 0; y < 33; y++)
      for (let x = 0; x < W; x++)
        p.p(x, y, y % 5 === 0 || (x + (Math.floor(y / 5) % 2) * 5) % 10 === 0 ? "#a5543f" : "#c46a4e");
    p.rect(10, 7, 17, 26, "#f4efe4");
    p.rect(12, 9, 13, 24, "#1f6f78");
    p.rect(14, 11, 9, 8, "#a9dbe6");
    p.rect(22, 22, 2, 2, "#f0b73f");
    p.rect(50, 9, 15, 13, "#f4efe4");
    p.rect(52, 11, 11, 9, "#7cc4d4");
    p.rect(57, 11, 1, 9, "#f4efe4");
    gnd("#8f8a84", "#aaa59d");
  }
  if (k === "hall") {
    p.rect(8, 6, 13, 16, "#7a4a2c");
    p.rect(10, 8, 9, 12, "#ffe7c2");
    p.rect(50, 8, 15, 25, "#8a5533");
    p.rect(52, 10, 11, 10, "#a56a42");
    p.rect(52, 22, 11, 10, "#a56a42");
    gnd("#7a4528", "#93583a");
  }
  if (k === "porch") {
    p.rect(0, 0, W, 5, "#f4efe4");
    for (const x of [6, 62]) {
      p.rect(x, 5, 5, 28, "#f4efe4");
      p.rect(x + 4, 5, 1, 28, "#b9b3a6");
    }
    bush(28, 32, 9, "#4f9a5c", "#2a6647");
    bush(48, 33, 8, "#4f9a5c", "#2a6647");
    gnd("#a5713f", "#bd8750");
  }
  if (k === "drive") {
    bush(10, 31, 10, "#4f9a5c", "#2a6647");
    p.rect(38, 9, 34, 24, "#e8dcc4");
    p.rect(43, 15, 24, 18, "#b9b3a6");
    for (let y = 17; y < 33; y += 4) p.rect(43, y, 24, 1, "#8f8a84");
    gnd("#6d6a70", "#85818a");
  }
  if (k === "patio") {
    const s = still ? 0 : Math.round(Math.sin(t * 2));
    p.rect(0, 18, W, 15, "#e8dcc4");
    p.rect(0, 17, W, 2, "#b9b3a6");
    bush(14 + s, 22, 8, "#4f9a5c", "#2a6647");
    p.rect(9, 28, 11, 6, "#b5552f");
    p.rect(40, 27, 20, 2, "#7a4a2c");
    p.rect(42, 29, 2, 6, "#7a4a2c");
    p.rect(56, 29, 2, 6, "#7a4a2c");
    gnd("#c9a77c", "#d9ba90");
  }
  const q = still ? 0 : Math.sin(t * 0.9),
    A = {
      garden: ["stranger", 30 + q * 9, 18],
      door: ["courier", 32 + q * 3, 18],
      hall: ["ana", 30 + q * 6, 18],
      porch: ["cat", 28 + q * 9, 26],
      drive: ["car", 14 + q * 7, 25],
    }[k];
  if (A)
    p.spr(
      SPR[A[0]],
      Math.round(A[1]),
      A[2],
      still
        ? false
        : k === "drive" || k === "porch"
          ? Math.cos(t * 0.9) > 0
          : k === "door"
            ? false
            : Math.cos(t * 0.9) < 0,
    );
  p.rect(3, 3, 3, 3, "#ff3b2a");
  p.flush();
}
/* 16x16 icons for the feature signs, one row per | */
const ICONS = {
  wall: `kkkkk.kkkkk.kkkk|kwwwk.kwwwk.kwwk|kwwwk.kwwwk.kwwk|kkkkk.kkkkk.kkkk|................|kkkkk.rrrrr.kkkk|kwwwk.rwwwr.kwwk|kwwwk.rwwwr.kwwk|kkkkk.rrrrr.kkkk|................|kkkkk.kkkkk.kkkk|kwwwk.kwwwk.kwwk|kwwwk.kwwwk.kwwk|kkkkk.kkkkk.kkkk`,
  clock: `.....kkkkkk.....|...kkwwwwwwkk...|..kwwwwkkwwwwk..|.kwwwwwkkwwwwwk.|.kwwwwwkkwwwwwk.|kwwwwwwkkwwwwwwk|kwwwwwwkkwwwwwwk|kwwwwwwrrrrrwwwk|kwwwwwwrrrrrwwwk|kwwwwwwwwwwwwwwk|.kwwwwwwwwwwwwk.|.kwwwwwwwwwwwwk.|..kwwwwwwwwwwk..|...kkwwwwwwkk...|.....kkkkkk.....`,
  live: `................|kkkkkkkkkkk.....|kwwwwwwwwwk...kk|kwwwrwwwwwk.kkkk|kwwwrrwwwwkkkkkk|kwwwrrrwwwkkkkkk|kwwwrrrrwwkkkkkk|kwwwrrrwwwkkkkkk|kwwwrrwwwwkkkkkk|kwwwrwwwwwk.kkkk|kwwwwwwwwwk...kk|kkkkkkkkkkk.....`,
  bat: `................|................|.kkkkkkkkkkkkk..|.kwwwwwwwwwwwk..|.kwrrwrrwwwwwkkk|.kwrrwrrwwwwwkkk|.kwrrwrrwwwwwkkk|.kwrrwrrwwwwwkkk|.kwwwwwwwwwwwk..|.kkkkkkkkkkkkk..`,
  drag: `.......kk.......|......kkkk......|.....kkkkkk.....|.......kk.......|..k....kk....k..|.kk....rr....kk.|kkkkkkrrrrkkkkkk|kkkkkkrrrrkkkkkk|.kk....rr....kk.|..k....kk....k..|.......kk.......|.....kkkkkk.....|......kkkk......|.......kk.......`,
  hide: `kk..............|.kk..kkkkkk.....|..kkkwwwwwwkk...|..kkkwwkkwwwwk..|.kwwkkkrrkwwwwk.|kwwwwkkrrkwwwwwk|kwwwwkrkkkwwwwwk|.kwwwwkkkkkwwwk.|..kwwwwwwwkkwk..|...kkwwwwwwkkk..|.....kkkkkk..kk.|..............kk`,
};
for (const k in ICONS) ICONS[k] = S(ICONS[k].replaceAll("|", "\n"));
