// Native coordinates are in mil, Y up. Drawing, hit testing and both sides of
// the comparison share one transform. The view is not a clearance calculator.
const colors = ["#37d6b0", "#699bff", "#ca8dff", "#f27b72", "#6ad4fc", "#eda457", "#b6df74"];
const colorOf = id => colors[id === 1 ? 0 : id === 2 ? 1 : 2 + Math.abs(id - 15) % 5];
const clamp = (x, min, max) => Math.min(max, Math.max(min, x));
const milMM = 0.0254;
const distance = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
const radians = deg => deg * Math.PI / 180;

function arcOf(row) {
  const [, , , x, y, u, v, , , angle] = row;
  if (!angle) return null;
  const sweep = radians(angle), f = 0.5 / Math.tan(sweep / 2);
  const cx = (x + u) / 2 - (v - y) * f, cy = (y + v) / 2 + (u - x) * f;
  return {cx, cy, r: Math.hypot(x - cx, y - cy), start: Math.atan2(y - cy, x - cx), sweep};
}

function segment(ctx, row) {
  const arc = arcOf(row);
  ctx.moveTo(row[3], row[4]);
  if (arc) {
    const {cx, cy, r, start, sweep} = arc;
    ctx.arc(cx, cy, r, start, start + sweep, sweep < 0);
  } else ctx.lineTo(row[5], row[6]);
}

function traceDistance(row, x, y) {
  const [, , , ax, ay, bx, by] = row, dx = bx - ax, dy = by - ay;
  const arc = arcOf(row);
  if (arc) {
    const {cx, cy, r, start, sweep} = arc, tau = 2 * Math.PI;
    const a = (Math.atan2(y - cy, x - cx) - start) * Math.sign(sweep);
    if ((a + tau) % tau <= Math.abs(sweep)) return Math.abs(Math.hypot(x - cx, y - cy) - r);
    return Math.min(Math.hypot(x - ax, y - ay), Math.hypot(x - bx, y - by));
  }
  const t = clamp(((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy || 1), 0, 1);
  return Math.hypot(x - ax - t * dx, y - ay - t * dy);
}

function polygon(path, points) {
  if (!points || !Number.isFinite(points[0]) || !Number.isFinite(points[1])) return false;
  let x = points[0], y = points[1], command = "L";
  path.moveTo(x, y);
  for (let i = 2; i < points.length;) {
    if (typeof points[i] === "string") command = points[i++];
    if (command !== "L" && command !== "ARC") return false;
    const angle = command === "ARC" ? points[i++] : 0;
    const u = points[i++], v = points[i++];
    if (![u, v, angle].every(Number.isFinite)) return false;
    const a = angle && arcOf([null, null, 0, x, y, u, v, 0, false, angle]);
    if (a) path.arc(a.cx, a.cy, a.r, a.start, a.start + a.sweep, a.sweep < 0);
    else path.lineTo(u, v);
    x = u; y = v;
  }
  return true;
}

function copperPaths(entries) {
  const paths = [];
  for (const [, layer, rows] of entries) {
    for (const [source, fill, width] of rows) {
      const path = new Path2D();
      const contours = Array.isArray(source[0]) ? source : [source];
      if (contours.every(ring => polygon(path, ring))) paths.push({layer, path, fill, width});
    }
  }
  return paths;
}

function extent(points) {
  let left = Infinity, right = -Infinity, low = Infinity, high = -Infinity;
  for (const [x, y] of points) {
    left = Math.min(x, left); right = Math.max(x, right);
    low = Math.min(y, low); high = Math.max(y, high);
  }
  return {x: (left + right) / 2, y: (high + low) / 2, w: right - left, h: high - low};
}

function prepareBoard(board) {
  const d = board.drawing;
  const tracks = [...d.lines, ...d.arcs];
  const netMap = new Map(d.nets.map(n => [n.net, {length: n.length, tracks: [], vias: [], pads: []}]));
  const points = [];
  for (const track of tracks) {
    netMap.get(track[1])?.tracks.push(track);
    points.push(track.slice(3, 5), track.slice(5, 7));
  }
  for (const via of d.vias) {
    netMap.get(via[1])?.vias.push(via);
    points.push(via.slice(2, 4));
  }
  for (const [ref, pads] of d.pads) {
    for (const p of pads) {
      points.push(p.slice(2, 4));
      netMap.get(p[1])?.pads.push({ref, p});
    }
  }
  if (!points.length) for (const part of d.components) points.push(part.slice(1, 3));
  const outline = new Path2D(), edges = new Path2D(), bounds = extent(points);
  let detached = false;
  for (const spec of d.outline) {
    if (spec[0] === "R") {
      const [, x, y, w, h, angle, radius] = spec;
      const frame = new Path2D(), transform = new DOMMatrix().translate(x, y).rotate(angle);
      frame.roundRect(0, -h, w, h, radius || 0);
      const center = transform.transformPoint({x: w / 2, y: -h / 2});
      if (Math.abs(center.x - bounds.x) > (w + bounds.w) / 2 ||
          Math.abs(center.y - bounds.y) > (h + bounds.h) / 2) {
        detached = true;
        continue;
      }
      outline.addPath(frame, transform);
      for (const [u, v] of [[0, 0], [w, 0], [w, -h], [0, -h]]) {
        const p = transform.transformPoint({x: u, y: v});
        points.push([p.x, p.y]);
      }
    } else {
      const part = new Path2D();
      if (polygon(part, spec)) edges.addPath(part);
    }
  }
  const widths = new Map(board.fix?.record.diff.width_changes.map(c => [c.id, c.after_mil]));
  const updates = new Map(board.fix?.updatedCopper?.map(c => [c[0], c]));
  const pours = d.copper || [];
  const complete = !board.fix || updates.size === board.fix.record.diff.repoured_geometry_changes.length;
  const unchanged = [], changed = [], fixed = [];
  for (const row of tracks) {
    if (!widths.has(row[0])) unchanged.push(row);
    else {
      changed.push(row);
      const copy = row.slice();
      copy[2] = widths.get(row[0]);
      fixed.push(copy);
    }
  }
  function batches(rows) {
    const entries = new Map();
    for (const row of rows) {
      const width = row[2], layer = row[7], key = layer + ":" + width;
      if (!entries.has(key)) entries.set(key, {width, layer, path: new Path2D()});
      segment(entries.get(key).path, row);
    }
    return [...entries.values()].sort((a, b) => b.layer - a.layer);
  }
  return {
    ...d, tracks, netMap, widths, outline, detached, edges, bounds: extent(points),
    pours, complete, updated: complete ? pours.map(c => updates.get(c[0]) || c) : [],
    base: batches(unchanged), before: batches(changed), after: batches(fixed),
    labels: d.components.slice().sort((a, b) => a[3] - b[3] || Number(b[0].startsWith("U")) - Number(a[0].startsWith("U"))),
  };
}

class BoardViewer {
  constructor(canvas, callbacks) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.cb = callbacks;
    this.active = new Map();
    this.w = this.h = 1;
    this.cx = this.cy = 0;
    this.s = this.fitScale = 1;
    this.listen();
    this.resize = new ResizeObserver(() => this.measure());
    this.resize.observe(canvas);
  }
  load(board, issues) {
    this.data = prepareBoard(board);
    this.layers = new Set(board.report.copper_layers.map(l => l.id));
    this.copperIds = new Set(this.layers);
    this.showCopper = false;
    this.showRats = false;
    this.mode = "none";
    this.split = 0.5;
    this.labels = this.markers = this.pads = this.vias = true;
    this.dim = false;
    this.issues = issues;
    this.selection = null;
    this.measure();
    this.fit();
  }
  measure() {
    const c = this.canvas;
    if (!this.data || !c.clientWidth || !c.clientHeight) return;
    const prev = this.s / this.fitScale;
    this.w = c.clientWidth; this.h = c.clientHeight;
    this.ratio = Math.min(3, Math.max(1.5, window.devicePixelRatio));
    c.width = Math.round(this.w * this.ratio);
    c.height = Math.round(this.h * this.ratio);
    this.fitScale = this.scaled(this.data.bounds);
    this.s = this.fitScale * prev;
    this.request();
  }
  scaled(bounds) {
    const toolbar = this.h < 440 ? 94 : 146;
    return Math.min(Math.max(60, this.w * 0.91) / Math.max(1, bounds.w),
      Math.max(50, this.h - toolbar) / Math.max(1, bounds.h));
  }
  fit() {
    if (!this.data) return;
    this.s = this.fitScale;
    this.cx = this.data.bounds.x; this.cy = this.data.bounds.y;
    this.request();
  }
  world(x, y) { return [(x - this.w / 2) / this.s + this.cx, (this.h / 2 - y) / this.s + this.cy]; }
  screen(x, y) { return [(x - this.cx) * this.s + this.w / 2, (this.cy - y) * this.s + this.h / 2]; }
  zoom(by, x = this.w / 2, y = this.h / 2) {
    const [u, v] = this.world(x, y);
    this.s = clamp(this.s * by, this.fitScale * 0.45, this.fitScale * 130);
    this.cx = u - (x - this.w / 2) / this.s;
    this.cy = v - (this.h / 2 - y) / this.s;
    this.request();
  }
  select(item, focus) {
    this.selection = item;
    if (this.copperIds.has(item?.layer)) this.layers.add(item.layer);
    if (focus) this.focus();
    this.request();
  }
  focus() {
    const sel = this.selection;
    if (!sel) return this.fit();
    if (this.copperIds.has(sel.layer)) this.layers.add(sel.layer);
    if (sel.point) {
      [this.cx, this.cy] = sel.point;
      const span = this.mode !== "none" ? 120 : 350;
      this.s = clamp(this.scaled({w: span, h: span * 0.72}), this.fitScale, this.fitScale * 90);
    } else {
      const coords = [];
      for (const path of sel.paths || []) {
        if (path.branch) {
          for (const row of path.branch) coords.push(row.slice(0, 2), row.slice(2, 4));
        } else {
          const net = this.data.netMap.get(path.net);
          for (const row of net?.tracks || []) coords.push(row.slice(3, 5), row.slice(5, 7));
          for (const pad of net?.pads || []) coords.push(pad.p.slice(2, 4));
        }
      }
      if (!coords.length) return this.fit();
      const box = extent(coords);
      this.cx = box.x; this.cy = box.y;
      this.s = clamp(this.scaled({w: box.w + 170, h: box.h + 170}), this.fitScale, this.fitScale * 45);
    }
    this.request();
  }
  request() {
    if (this.frame || !this.data) return;
    this.frame = requestAnimationFrame(() => {
      this.frame = null;
      this.paint();
    });
  }
  paint() {
    const ctx = this.ctx, {w, h, ratio, s} = this;
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, w, h);
    const [x, y] = this.screen(0, 0);
    const step = 100 * s * 2 ** Math.ceil(Math.log2(16 / (100 * s)));
    this.canvas.style.backgroundSize = `${step}px ${step}px`;
    this.canvas.style.backgroundPosition = `${x % step - step / 2}px ${y % step - step / 2}px`;
    const pass = (after, left, width) => {
      ctx.save();
      ctx.beginPath(); ctx.rect(left, 0, width, h); ctx.clip();
      ctx.translate(x, y); ctx.scale(s, -s);
      this.paintBoard(ctx, after);
      ctx.restore();
    };
    if (this.mode === "split") {
      pass(false, 0, w * this.split);
      pass(true, w * this.split, w * (1 - this.split));
    } else pass(this.mode === "after", 0, w);
    if (this.labels && !this.selection?.target) this.paintLabels(ctx);
    if (this.selection?.ref) this.paintLocation(ctx, this.selection);
    else if (this.markers && this.mode === "none") this.paintIssues(ctx);
    if (this.selection?.target) this.paintEnds(ctx);
    this.cb.scale(s / this.fitScale, s);
  }
  paintBoard(ctx, after) {
    const {s, data, selection: sel} = this;
    ctx.fillStyle = "#102d30";
    ctx.fill(data.outline);
    ctx.lineWidth = 1.35 / s;
    ctx.strokeStyle = "#729d93";
    ctx.stroke(data.outline); ctx.stroke(data.edges);
    ctx.lineCap = ctx.lineJoin = "round";
    const faded = this.dim;
    if (this.showCopper && (this.mode === "none" || data.complete)) {
      // The filled-region API uses 10 mil per unit, unlike component and line APIs.
      ctx.save();
      ctx.scale(10, 10);
      const list = after ? (data.afterCopper ??= copperPaths(data.updated)) :
        (data.beforeCopper ??= copperPaths(data.pours));
      ctx.globalAlpha = faded ? 0.13 : this.layers.size === 1 ? 0.47 : 0.17;
      for (const item of list) {
        if (!this.layers.has(item.layer)) continue;
        ctx.fillStyle = ctx.strokeStyle = colorOf(item.layer);
        if (item.fill) ctx.fill(item.path, "evenodd");
        else if (item.width > 0) { ctx.lineWidth = item.width; ctx.stroke(item.path); }
      }
      ctx.restore();
    }
    for (const groups of [data.base, after ? data.after : data.before]) {
      for (const {layer, width, path} of groups) {
        if (!this.layers.has(layer)) continue;
        ctx.globalAlpha = faded ? 0.24 : layer === 1 || this.layers.size === 1 ? 0.92 : 0.79;
        ctx.strokeStyle = colorOf(layer);
        ctx.lineWidth = Math.max(width, 0.72 / s);
        ctx.stroke(path);
      }
    }
    ctx.globalAlpha = faded ? 0.33 : 1;
    if (this.vias && this.layers.size) {
      for (const [, , x, y, hole, size] of data.vias) {
        if (!this.inView(x, y, size)) continue;
        ctx.beginPath(); ctx.arc(x, y, size / 2, 0, Math.PI * 2);
        ctx.fillStyle = "#9cb9b2"; ctx.fill();
        ctx.beginPath(); ctx.arc(x, y, hole / 2, 0, Math.PI * 2);
        ctx.fillStyle = "#0a171f"; ctx.fill();
      }
    }
    if (this.pads) {
      for (const [, pads] of data.pads) {
        for (const pad of pads) {
          if (!this.layers.has(pad[4]) && !(pad[4] === 12 && this.layers.size)) continue;
          if (!this.inView(pad[2], pad[3], 200)) continue;
          this.paintPad(ctx, pad, pad[4] === 2 ? "#c79658" : "#ffce74");
        }
      }
    }
    ctx.globalAlpha = 1;
    if (this.showRats && data.rats) {
      ctx.save(); ctx.setLineDash([5 / s, 3 / s]);
      for (const {start, end, net} of data.rats.items) {
        if (!start || !end) continue;
        const active = sel?.paths?.some(p => p.net === net);
        ctx.strokeStyle = active ? "#ffee83" : "#f0ddffc0";
        ctx.lineWidth = (active ? 1.8 : 0.85) / s;
        ctx.beginPath(); ctx.moveTo(start.x, start.y); ctx.lineTo(end.x, end.y); ctx.stroke();
      }
      ctx.restore();
    }
    for (const path of sel?.paths || []) {
      ctx.strokeStyle = path.color;
      ctx.globalAlpha = this.mode === "none" ? 1 : 0.44;
      if (path.branch) {
        ctx.beginPath();
        for (const [x, y, u, v, layer] of path.branch) {
          if (!this.layers.has(layer)) continue;
          ctx.moveTo(x, y); ctx.lineTo(u, v);
        }
        ctx.lineWidth = Math.max(2.2 / s, 4); ctx.stroke();
      } else {
        const net = data.netMap.get(path.net);
        for (const row of net?.tracks || []) {
          if ((sel.row && row[0] === sel.id) || !this.layers.has(row[7])) continue;
          ctx.beginPath(); segment(ctx, row);
          ctx.lineWidth = Math.max((after && data.widths.get(row[0])) || row[2], 2.2 / s);
          ctx.stroke();
        }
        for (const {p} of net?.pads || []) {
          if (this.pads && (this.layers.has(p[4]) || p[4] === 12)) this.paintPad(ctx, p, path.color);
        }
      }
    }
    ctx.globalAlpha = 1;
    if (sel?.row && this.layers.has(sel.row[7])) {
      const width = (after && data.widths.get(sel.id)) || sel.row[2];
      ctx.beginPath(); segment(ctx, sel.row);
      ctx.strokeStyle = "#091513"; ctx.lineWidth = Math.max(width, 3 / s) + 2.4 / s; ctx.stroke();
      ctx.strokeStyle = after ? "#83ffb7" : this.mode !== "none" ? "#ff907a" : "#ffd654";
      ctx.lineWidth = Math.max(width, 3 / s); ctx.stroke();
    }
  }
  inView(x, y, margin) {
    return (Math.abs(x - this.cx) - margin) * this.s <= this.w / 2 &&
      (Math.abs(y - this.cy) - margin) * this.s <= this.h / 2;
  }
  paintPad(ctx, p, color) {
    const [, , x, y, , shape, rotation, hole] = p;
    if (!Array.isArray(shape)) return;
    const [type, w, h, radius] = shape;
    ctx.beginPath(); ctx.fillStyle = color;
    if (type === "POLYGON") {
      if (polygon(ctx, w)) ctx.fill();
      return;
    }
    if (!(w > 0 && h > 0)) return;
    ctx.save();
    ctx.translate(x, y); ctx.rotate(radians(rotation || 0));
    if (type === "ELLIPSE") ctx.ellipse(0, 0, w / 2, h / 2, 0, 0, Math.PI * 2);
    else if (type === "OVAL" || type === "RECT") {
      ctx.roundRect(-w / 2, -h / 2, w, h, type === "OVAL" ? Math.min(w, h) / 2 : Math.max(0, radius || 0));
    }
    ctx.fill();
    if (hole) {
      const [kind, a, b] = hole;
      ctx.fillStyle = "#0a161f"; ctx.beginPath();
      if (kind === "ROUND") ctx.arc(0, 0, a / 2, 0, Math.PI * 2);
      if (kind === "SLOT") ctx.roundRect(-a / 2, -b / 2, a, b, Math.min(a, b) / 2);
      ctx.fill();
    }
    ctx.restore();
  }
  paintLabels(ctx) {
    const taken = [];
    const scale = this.s / this.fitScale;
    const small = this.w < 460 && scale < 2;
    ctx.font = `600 ${small ? 9 : 11}px Consolas, monospace`;
    ctx.textBaseline = "middle"; ctx.textAlign = "center";
    for (const [ref, x, y, layer] of this.data.labels) {
      if (!this.layers.has(layer) || !this.inView(x, y, 0) || !ref) continue;
      if (scale < 2.4 && !/^(U\d|USB|J\d|H\d|SW\d)/.test(ref)) continue;
      const [a, b] = this.screen(x, y), w = ctx.measureText(ref).width + 7;
      if (taken.some(([u, v, n]) => Math.abs(u - a) < (n + w) / 2 + 4 && Math.abs(v - b) < 18)) continue;
      if (this.selection?.point && distance(this.screen(...this.selection.point), [a, b]) < 29) continue;
      taken.push([a, b, w]);
      ctx.fillStyle = "#09181ee3"; ctx.beginPath(); ctx.roundRect(a - w / 2, b - 8, w, 15, 3); ctx.fill();
      ctx.fillStyle = "#f0fffa"; ctx.fillText(ref, a, b);
    }
  }
  paintEnds(ctx) {
    const sel = this.selection;
    const groups = new Map();
    for (const path of sel.paths) {
      for (const {ref, p} of this.data.netMap.get(path.net)?.pads || []) {
        if (!(ref === sel.target || ref === "U1") || !this.layers.has(p[4])) continue;
        const [x, y] = this.screen(p[2], p[3]);
        if (!groups.has(ref)) groups.set(ref, {points: [], pins: []});
        groups.get(ref).points.push([x, y]);
        groups.get(ref).pins.push(p[0]);
        ctx.beginPath(); ctx.arc(x, y, 4.3, 0, 2 * Math.PI); ctx.fillStyle = path.color; ctx.fill();
        ctx.lineWidth = 1.4; ctx.strokeStyle = "#102020"; ctx.stroke();
      }
    }
    if (!this.labels) return;
    ctx.font = "bold 12px Consolas, monospace"; ctx.textBaseline = "middle"; ctx.textAlign = "center";
    for (const [ref, group] of groups) {
      const {x, y, w} = extent(group.points);
      if (x < 0 || x > this.w || y < 0 || y > this.h) continue;
      const label = ref + " · " + group.pins.join("/");
      const width = ctx.measureText(label).width + 16;
      const offset = (w + width) / 2 + 16;
      const u = x + offset + width / 2 < this.w ? x + offset : x - offset;
      if (u < width / 2) continue;
      ctx.fillStyle = "#0b1b20f0"; ctx.strokeStyle = "#93bcb4"; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.roundRect(u - width / 2, y - 11, width, 22, 4); ctx.fill(); ctx.stroke();
      ctx.fillStyle = "#f0fffa"; ctx.fillText(label, u, y);
    }
  }
  visible(issue) { return !this.copperIds.has(issue.layer) || this.layers.has(issue.layer); }
  paintIssues(ctx) {
    const sel = this.selection;
    if (!sel || !Number.isInteger(sel.index)) return;
    for (const issue of this.issues) {
      if (this.issueFilter && !this.issueFilter.has(issue.index)) continue;
      if (!issue.point || !this.visible(issue) || issue.index === sel.index) continue;
      const [x, y] = this.screen(...issue.point);
      ctx.lineWidth = 1.4; ctx.strokeStyle = "#ff7e6a"; ctx.fillStyle = "#ec3f2f99";
      ctx.beginPath(); ctx.arc(x, y, 4, 0, 2 * Math.PI); ctx.fill(); ctx.stroke();
    }
    if (this.issueFilter && !this.issueFilter.has(sel.index)) return;
    this.paintLocation(ctx, sel);
  }
  paintLocation(ctx, sel) {
    if (!sel.point || !this.visible(sel) || !this.inView(...sel.point, 0)) return;
    const [x, y] = this.screen(...sel.point);
    const small = this.w < 460, radius = small ? 8 : 12;
    ctx.beginPath(); ctx.arc(x, y, radius, 0, 2 * Math.PI);
    ctx.lineWidth = 4; ctx.strokeStyle = "#10201eba"; ctx.stroke();
    ctx.lineWidth = 2; ctx.strokeStyle = "#ffe379"; ctx.stroke();
    const label = sel.label.length > 20 ? sel.label.slice(0, 19) + "…" : sel.label;
    ctx.font = `bold ${small ? 11 : 12}px Consolas, monospace`;
    const width = Math.ceil(ctx.measureText(label).width) + 21, height = small ? 22 : 26;
    const side = x + width + 62 < this.w ? 1 : -1;
    const lx = clamp(x + side * (small ? 34 : 51) - (side === 1 ? 0 : width), 6, this.w - width - 6);
    const dy = (y < 116 ? 1 : -1) * (small ? 32 : 48);
    const ly = clamp(y + dy, 58, Math.max(58, this.h - 66));
    ctx.beginPath(); ctx.moveTo(x + side * radius * 0.7, y + Math.sign(dy) * radius * 0.7);
    ctx.lineTo(x + Math.abs(ly - y) * side, ly); ctx.lineTo(lx + width / 2, ly);
    ctx.lineWidth = 1.5; ctx.stroke();
    ctx.fillStyle = "#ffe184"; ctx.beginPath(); ctx.roundRect(lx, ly - height / 2, width, height, 4); ctx.fill();
    ctx.fillStyle = "#302814"; ctx.textAlign = "center"; ctx.textBaseline = "middle";
    ctx.fillText(label, lx + width / 2, ly);
  }
  pick(x, y) {
    const [u, v] = this.world(x, y);
    if (this.markers && this.mode === "none" && Number.isInteger(this.selection?.index)) {
      const hits = this.issues.filter(i => (!this.issueFilter || this.issueFilter.has(i.index)) && i.point && this.visible(i)
        && distance(i.point, [u, v]) * this.s < 12);
      hits.sort((a, b) => distance(a.point, [u, v]) - distance(b.point, [u, v]));
      if (hits.length) return this.cb.pick("issue", hits[0].index);
    }
    if (this.mode !== "none") return;
    let best = 7 / this.s, net;
    for (const row of this.data.tracks) {
      if (!row[1] || !this.layers.has(row[7])) continue;
      const d = traceDistance(row, u, v) - row[2] / 2;
      if (d < best) { best = d; net = row[1]; }
    }
    if (this.pads) {
      for (const [, pads] of this.data.pads) for (const [, n, a, b, layer, shape] of pads) {
        if (!n || !(layer === 12 || this.layers.has(layer)) || !shape) continue;
        const d = Math.hypot(u - a, v - b) - Math.min(shape[1], shape[2]) / 2;
        if (d < best) { best = d; net = n; }
      }
    }
    if (net && this.data.netMap.has(net)) this.cb.pick("net", net);
  }
  listen() {
    const c = this.canvas;
    const local = e => {
      const r = c.getBoundingClientRect();
      return [e.clientX - r.left, e.clientY - r.top];
    };
    c.addEventListener("wheel", e => {
      e.preventDefault();
      this.zoom(Math.exp(-clamp(e.deltaY * (e.deltaMode ? 0.03 : 0.0016), -0.6, 0.6)), ...local(e));
    }, {passive: false});
    c.addEventListener("pointerdown", e => {
      if (e.button !== 0 && e.button !== 1) return;
      c.setPointerCapture(e.pointerId);
      this.active.set(e.pointerId, local(e));
      this.drag = this.active.size > 1 || e.button === 1;
      this.start = local(e);
      c.classList.add("grabbing");
    });
    c.addEventListener("pointermove", e => {
      const [x, y] = local(e), last = this.active.get(e.pointerId);
      this.cb.cursor(...this.world(x, y));
      if (!last) return;
      if (distance([x, y], this.start) > 3) this.drag = true;
      const other = [...this.active.entries()].find(([id]) => id !== e.pointerId)?.[1];
      this.active.set(e.pointerId, [x, y]);
      if (other) {
        this.zoom(distance([x, y], other) / Math.max(1, distance(last, other)), ...other);
      } else {
        this.cx -= (x - last[0]) / this.s; this.cy += (y - last[1]) / this.s;
        this.request();
      }
    });
    const finish = e => {
      if (e.type === "pointerup" && !this.drag && this.active.has(e.pointerId)) this.pick(...local(e));
      this.active.delete(e.pointerId);
      if (!this.active.size) c.classList.remove("grabbing");
    };
    c.addEventListener("pointerup", finish);
    c.addEventListener("pointercancel", finish);
    c.addEventListener("pointerleave", () => this.cb.cursor());
  }
}
