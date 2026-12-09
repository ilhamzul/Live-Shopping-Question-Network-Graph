/* Live shopping scene (procedural canvas animation, no assets) — light version.
   Performance rules:
   - everything that does not move (wall, shelves, shelf items, torso, desk) is painted ONCE into a cached layer and only repainted when
     a product is taken from / put back on the shelf;
   - product tiles (with emoji) are pre-rendered once per product and only scaled while moving;
   - no blur filters, no shadow blur, 1x pixel density, one frame is drawn once and copied to the second phone;
   - the page caps the frame rate (see index.html), and the scene can be switched off completely.
   show(job): reach for the product on the shelf -> grab -> bring to camera -> explain (speech bubble above head) -> put back. */
(function () {
  const W = 348, H = 728, CX = 174;
  const ease = t => (t < .5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2);
  const lerp = (a, b, t) => a + (b - a) * t;
  const cl = (x, a = 0, b = 1) => Math.max(a, Math.min(b, x));
  const SHOULDER = { L: { x: CX - 62, y: 404 }, R: { x: CX + 62, y: 404 } };
  const REST = { L: { x: CX - 72, y: 530 }, R: { x: CX + 72, y: 530 } };
  const SHOW = { x: CX, y: 462, size: 118 };
  const SLOT = 38, PAD = 4;
  const EMOJI = '"Apple Color Emoji","Segoe UI Emoji","Noto Color Emoji",sans-serif';
  const SKIN = "#f0c4a0", HAIR = "#2a1c18", SHIRT = "#1f8a8f", SHIRT_D = "#17696d";
  const mk = (w, h) => { const c = document.createElement("canvas"); c.width = w; c.height = h; return c; };

  function rr(g, x, y, w, h, r) {
    g.beginPath(); g.moveTo(x + r, y); g.arcTo(x + w, y, x + w, y + h, r); g.arcTo(x + w, y + h, x, y + h, r);
    g.arcTo(x, y + h, x, y, r); g.arcTo(x, y, x + w, y, r); g.closePath();
  }
  // two-bone arm; picks the elbow that hangs lower and bows outward
  function ik(sx, sy, tx, ty, l1, l2, side) {
    let dx = tx - sx, dy = ty - sy, d = Math.hypot(dx, dy);
    const max = l1 + l2 - 1, min = Math.abs(l1 - l2) + 1;
    if (d > max) { dx *= max / d; dy *= max / d; d = max; }
    if (d < min) d = min;
    const a = Math.atan2(dy, dx), ang = Math.acos(cl((l1 * l1 + d * d - l2 * l2) / (2 * l1 * d), -1, 1));
    const cand = [a + ang, a - ang].map(e => ({ ex: sx + Math.cos(e) * l1, ey: sy + Math.sin(e) * l1 }));
    const score = c => c.ey + 0.6 * (side === "L" ? CX - c.ex : c.ex - CX);
    const e = score(cand[0]) >= score(cand[1]) ? cand[0] : cand[1];
    return { ex: e.ex, ey: e.ey, hx: sx + dx, hy: sy + dy };
  }

  class LiveScene {
    constructor(canvases, speeches) {
      this.cv = canvases; this.sp = speeches;
      this.tg = canvases.map(c => { c.width = W; c.height = H; return c.getContext("2d", { alpha: false }); });
      this.bg = mk(W, H); this.bgDirty = true;
      this.vig = this.makeVignette();
      this.tc = {};                       // tile bitmap cache
      this.slots = [];
      const xs = { L: [34, 76], R: [272, 314] };
      ["L", "R"].forEach(side => [322, 382, 442].forEach(y => xs[side].forEach(x => this.slots.push({ x, y, side, item: null }))));
      this.t = 0; this.pt = 0; this.phase = "idle"; this.job = null; this.queue = null; this.slot = null; this.held = null;
      this.text = ""; this._text = null; this.speaking = false; this.lineIdx = 0; this.charT = 0; this.holdT = 0; this.rf = null; this.placed = false; this.tilt = 0; this.gest = ""; this.gt = 0; this.gestFor = -1;
    }
    stock(items) { items.slice(0, this.slots.length).forEach((it, i) => { this.slots[i].item = it; }); this.bgDirty = true; }
    busy() { return this.phase !== "idle"; }
    // a viewer asked something about the product on camera: the host reads it and answers, right after the current line
    inject(job, extra) {
      if (this.job && this.job.id === job.id && this.busy() && this.phase !== "return") {
        if (this.job.lines.length - this.lineIdx > 8) return;           // don't pile up
        const at = Math.min(this.job.lines.length, Math.max(this.lineIdx + 1, 1));
        this.job.lines.splice(at, 0, ...extra);
      } else if (!this.busy() || this.phase === "return") {
        this.show(Object.assign({}, job, { lines: extra.concat(["Ada lagi yang mau ditanya? Tulis di chat ya!"]) }));
      }
    }
    reset() {   // back to a calm idle pose (used when animation is switched off)
      if (this.held && this.slot) { this.slot.item = this.held; this.held = null; this.bgDirty = true; }
      this.phase = "idle"; this.queue = null; this.text = ""; this.speaking = false; this.tilt = 0; this.pt = 0;
    }

    show(job) {
      if (this.phase === "idle") this.start(job);
      else { this.queue = job; if (this.phase !== "return") this.beginReturn(); }
    }
    start(job) {
      this.job = job; this.queue = null;
      let sl = this.slots.find(s => s.item && s.item.id === job.id);
      if (!sl) { sl = this.slots[job.id % this.slots.length]; sl.item = { id: job.id, emoji: job.emoji, bg: job.bg }; this.bgDirty = true; }
      this.slot = sl; this.held = null; this.phase = "reach"; this.pt = 0; this.text = ""; this.speaking = false;
    }
    beginReturn() { this.rf = this.pose(); this.gest = ""; this.phase = "return"; this.pt = 0; this.placed = false; this.text = ""; this.speaking = false; }

    pose() {
      const s = this.slot, side = s ? s.side : "L", rest = REST[side];
      const hold = (px, py, size, rot) => ({ hold: true, px, py, size, rot, hx: px, hy: py + size * 0.42 });
      switch (this.phase) {
        case "idle": return { hold: false, hx: rest.x, hy: rest.y };
        case "reach": { const k = ease(cl(this.pt / 900)); return { hold: false, hx: lerp(rest.x, s.x, k), hy: lerp(rest.y, s.y + 8, k) }; }
        case "grab": return hold(s.x, s.y, SLOT, 0);
        case "bring": { const k = ease(cl(this.pt / 1000)); return hold(lerp(s.x, SHOW.x, k), lerp(s.y, SHOW.y, k), lerp(SLOT, SHOW.size, k), lerp(0, -.05, k)); }
        case "explain": {
          const sx = Math.sin(this.t / 700) * 7, sy = Math.cos(this.t / 900) * 5;
          let rot = Math.sin(this.t / 1100) * .07, size = SHOW.size, py = SHOW.y + sy, scx = 1;
          if (this.gest === "read") { py += 16; rot += .12; size *= .94; }                                  // lowers the product, reads the chat
          else if (this.gest === "turn") { const k = cl(this.gt / 1400); size += 14 * Math.sin(Math.PI * k); scx = Math.max(.2, Math.abs(Math.cos(Math.PI * 2 * k))); }   // turns it around to show
          const h = hold(SHOW.x + sx, py, size, rot); h.sx = scx; return h;
        }
        case "return": {
          const r = this.rf;
          if (r.hold) {
            if (this.pt < 700) { const k = ease(this.pt / 700); return hold(lerp(r.px, s.x, k), lerp(r.py, s.y, k), lerp(r.size, SLOT, k), lerp(r.rot, 0, k)); }
            const k = ease(cl((this.pt - 700) / 400)); const from = { x: s.x, y: s.y + SLOT * 0.42 };
            return { hold: false, hx: lerp(from.x, rest.x, k), hy: lerp(from.y, rest.y, k) };
          }
          const k = ease(cl(this.pt / 500)); return { hold: false, hx: lerp(r.hx, rest.x, k), hy: lerp(r.hy, rest.y, k) };
        }
      }
    }

    tick(dt) {
      this.t += dt; this.pt += dt;
      const ph = this.phase;
      if (ph === "reach" && this.pt >= 900) { this.phase = "grab"; this.pt = 0; this.held = this.slot.item; this.slot.item = null; this.bgDirty = true; }
      else if (ph === "grab" && this.pt >= 250) { this.phase = "bring"; this.pt = 0; }
      else if (ph === "bring" && this.pt >= 1000) { this.phase = "explain"; this.pt = 0; this.lineIdx = 0; this.charT = 0; this.holdT = 0; this.gestFor = -1; }
      else if (ph === "explain") {
        const lines = this.job.lines, L = lines[this.lineIdx], line = typeof L === "string" ? L : (L ? L.t : "");
        if (this.gestFor !== this.lineIdx) { this.gestFor = this.lineIdx; this.gest = (L && typeof L === "object" && L.g) || ""; this.gt = 0; }
        this.gt += dt;
        this.charT += dt;
        const n = Math.min(line.length, Math.floor(this.charT / 32));
        this.text = line.slice(0, n); this.speaking = n < line.length;
        if (n >= line.length) {
          this.holdT += dt;
          if (this.holdT > 1500) {
            this.lineIdx++; this.charT = 0; this.holdT = 0;
            if (this.lineIdx >= lines.length) this.beginReturn();
          }
        }
      } else if (ph === "return") {
        if (this.rf.hold && !this.placed && this.pt >= 700) { this.slot.item = this.held; this.held = null; this.placed = true; this.bgDirty = true; }
        if (this.pt >= (this.rf.hold ? 1100 : 500)) {
          if (this.held) { this.slot.item = this.held; this.held = null; this.bgDirty = true; }
          this.phase = "idle"; this.pt = 0;
          if (this.queue) this.start(this.queue);
        }
      }
      const target = (this.phase === "reach" || this.phase === "grab" || (this.phase === "return" && this.pt < 700)) && this.slot ? (this.slot.side === "L" ? -.1 : .1)
        : (this.phase === "explain" && this.gest === "read" ? .07 : 0);
      this.tilt = lerp(this.tilt, target, 0.12);
    }

    /* ---------------- cached pieces ---------------- */
    makeVignette() {
      const c = mk(W, H), g = c.getContext("2d"), v = g.createRadialGradient(CX, 380, 180, CX, 380, 480);
      v.addColorStop(0, "rgba(0,0,0,0)"); v.addColorStop(1, "rgba(0,0,0,.4)"); g.fillStyle = v; g.fillRect(0, 0, W, H); return c;
    }
    tileBmp(item, size) {                 // pre-rendered product tile (emoji included)
      const key = item.id + ":" + size; let b = this.tc[key];
      if (!b) {
        const n = size + PAD * 2; b = mk(n, n); const g = b.getContext("2d"); g.translate(n / 2, n / 2);
        rr(g, -size / 2, -size / 2, size, size, size * .16); g.fillStyle = item.bg; g.fill();
        const gr = g.createLinearGradient(0, -size / 2, 0, size / 2); gr.addColorStop(0, "rgba(255,255,255,.6)"); gr.addColorStop(1, "rgba(255,255,255,0)");
        rr(g, -size / 2, -size / 2, size, size, size * .16); g.fillStyle = gr; g.fill();
        g.lineWidth = Math.max(1, size * .03); g.strokeStyle = "rgba(255,255,255,.85)"; g.stroke();
        g.font = `${Math.round(size * .6)}px ${EMOJI}`; g.textAlign = "center"; g.textBaseline = "middle"; g.fillText(item.emoji, 0, size * .03);
        this.tc[key] = b;
      }
      return b;
    }
    paintBg() {                           // wall + shelves + shelf items + torso + desk: repainted only when the shelf changes
      const g = this.bg.getContext("2d");
      const wall = g.createLinearGradient(0, 0, 0, H); wall.addColorStop(0, "#dcb88f"); wall.addColorStop(.55, "#b07b52"); wall.addColorStop(1, "#6b4429");
      g.fillStyle = wall; g.fillRect(0, 0, W, H);
      const glow = g.createRadialGradient(CX, 330, 20, CX, 330, 300); glow.addColorStop(0, "rgba(255,240,210,.45)"); glow.addColorStop(1, "rgba(255,240,210,0)");
      g.fillStyle = glow; g.fillRect(0, 0, W, H);
      [[4, 92], [252, 92]].forEach(([x, w]) => { rr(g, x, 296, w, 178, 10); g.fillStyle = "rgba(55,32,18,.38)"; g.fill(); });
      [322, 382, 442].forEach(y => [[8, 84], [256, 84]].forEach(([x, w]) => {
        g.fillStyle = "#7a4b2a"; g.fillRect(x, y + 22, w, 6); g.fillStyle = "rgba(255,255,255,.25)"; g.fillRect(x, y + 22, w, 1.5);
      }));
      this.slots.forEach(s => {
        if (s.item) { const b = this.tileBmp(s.item, SLOT); g.drawImage(b, s.x - b.width / 2, s.y - b.height / 2); }
        else { g.fillStyle = "rgba(0,0,0,.12)"; rr(g, s.x - SLOT / 2, s.y - SLOT / 2, SLOT, SLOT, 6); g.fill(); }
      });
      g.fillStyle = SHIRT; g.beginPath(); g.moveTo(CX - 78, 398); g.quadraticCurveTo(CX, 372, CX + 78, 398); g.lineTo(CX + 92, 600); g.lineTo(CX - 92, 600); g.closePath(); g.fill();
      g.fillStyle = SHIRT_D; g.beginPath(); g.moveTo(CX - 24, 382); g.lineTo(CX, 420); g.lineTo(CX + 24, 382); g.closePath(); g.fill();
      const desk = g.createLinearGradient(0, 548, 0, H); desk.addColorStop(0, "#8a5a36"); desk.addColorStop(1, "#4a2c18");
      g.fillStyle = desk; g.fillRect(0, 548, W, H - 548); g.fillStyle = "rgba(255,255,255,.22)"; g.fillRect(0, 548, W, 2);
      this.bgDirty = false;
    }

    /* ---------------- per-frame drawing (only what moves) ---------------- */
    arm(g, side, hx, hy) {
      const s = SHOULDER[side], r = ik(s.x, s.y, hx, hy, 96, 92, side);
      g.lineCap = "round"; g.lineJoin = "round";
      g.strokeStyle = SHIRT_D; g.lineWidth = 30; g.beginPath(); g.moveTo(s.x, s.y); g.lineTo(r.ex, r.ey); g.stroke();
      g.strokeStyle = SHIRT; g.lineWidth = 26; g.beginPath(); g.moveTo(r.ex, r.ey); g.lineTo(r.hx, r.hy); g.stroke();
      return r;
    }
    hand(g, r) { g.fillStyle = SKIN; g.beginPath(); g.arc(r.hx, r.hy, 13, 0, Math.PI * 2); g.fill(); }

    draw() {
      if (this.bgDirty) this.paintBg();
      const g = this.tg[0], t = this.t, p = this.pose(), side = this.slot ? this.slot.side : "L", other = side === "L" ? "R" : "L";
      g.drawImage(this.bg, 0, 0);
      // head
      const bob = Math.sin(t / 650) * 1.6;
      g.save(); g.translate(CX, 376); g.rotate(this.tilt); g.translate(-CX, -376 + bob);
      g.fillStyle = SKIN; g.fillRect(CX - 11, 352, 22, 28);
      g.fillStyle = HAIR; g.beginPath(); g.ellipse(CX, 338, 46, 50, 0, 0, Math.PI * 2); g.fill();
      g.fillStyle = SKIN; g.beginPath(); g.arc(CX, 338, 38, 0, Math.PI * 2); g.fill();
      g.fillStyle = HAIR; g.beginPath(); g.moveTo(CX - 40, 336); g.quadraticCurveTo(CX - 30, 288, CX + 4, 296); g.quadraticCurveTo(CX + 36, 298, CX + 40, 336);
      g.quadraticCurveTo(CX + 22, 312, CX - 8, 314); g.quadraticCurveTo(CX - 28, 316, CX - 40, 336); g.fill();
      const blink = (t % 3600) < 120 ? .12 : 1, reading = this.phase === "explain" && (this.gest === "read" || this.gest === "turn");
      const gx = this.phase === "reach" || this.phase === "grab" ? (side === "L" ? -2.4 : 2.4) : (this.gest === "read" ? 2.4 : 0), gy = reading ? 3 : 0;
      g.fillStyle = "#fff"; [-14, 14].forEach(dx => { g.beginPath(); g.ellipse(CX + dx, 340, 6, 6.5 * blink, 0, 0, Math.PI * 2); g.fill(); });
      g.fillStyle = "#2a1c18"; [-14, 14].forEach(dx => { g.beginPath(); g.ellipse(CX + dx + gx, 340 + gy, 3.2, 3.6 * blink, 0, 0, Math.PI * 2); g.fill(); });
      g.strokeStyle = "#3a2820"; g.lineWidth = 2; g.lineCap = "round"; g.beginPath(); g.moveTo(CX - 21, 328); g.lineTo(CX - 8, 326); g.moveTo(CX + 8, 326); g.lineTo(CX + 21, 328); g.stroke();
      g.fillStyle = "rgba(255,120,120,.25)"; [-22, 22].forEach(dx => { g.beginPath(); g.arc(CX + dx, 352, 6, 0, Math.PI * 2); g.fill(); });
      if (this.speaking) { const o = 3 + 5 * Math.abs(Math.sin(t / 85)); g.fillStyle = "#7a2a2a"; g.beginPath(); g.ellipse(CX, 360, 8, o, 0, 0, Math.PI * 2); g.fill(); }
      else { g.strokeStyle = "#a04848"; g.lineWidth = 2.4; g.beginPath(); g.arc(CX, 355, 9, .15 * Math.PI, .85 * Math.PI); g.stroke(); }
      g.restore();
      // arms + product
      const rp = REST[other], ra = this.arm(g, other, rp.x + Math.sin(t / 900) * 2, rp.y); this.hand(g, ra);
      const a = this.arm(g, side, p.hx, p.hy);
      if (p.hold) {
        const item = this.held || (this.slot && this.slot.item);
        if (item) {
          const big = this.tileBmp(item, SHOW.size), k = p.size / SHOW.size, w = big.width * k, h = big.height * k;
          g.save(); g.translate(p.px, p.py); g.rotate(p.rot); g.scale(p.sx || 1, 1);
          g.fillStyle = "rgba(0,0,0,.22)"; rr(g, -p.size / 2 + 2, -p.size / 2 + p.size * .07, p.size, p.size, p.size * .16); g.fill();   // cheap shadow, no blur
          g.drawImage(big, -w / 2, -h / 2, w, h); g.restore();
        }
      }
      this.hand(g, a);
      g.drawImage(this.vig, 0, 0);
      // copy the finished frame to the second phone
      for (let i = 1; i < this.tg.length; i++) this.tg[i].drawImage(this.cv[0], 0, 0);
      if (this._text !== this.text) {
        this._text = this.text;
        this.sp.forEach(e => { e.textContent = this.text; e.classList.toggle("show", !!this.text); });
      }
    }
  }
  window.LiveScene = LiveScene;
})();
