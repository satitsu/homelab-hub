// Positions for the virtualization map. Each machine sits in the centre of a circle with
// what runs inside it around, and those circles nest: server > VM > containers. Circles
// never overlap, however uneven they are.
const LEAF = 40;    // radius a machine with nothing inside takes up, label included
const CENTER = 62;  // the same for the one in the middle

/** roots: [{id, children: [...]}] -> {id: {x, y}} */
export function clusterPositions(roots, aspect = 1.6) {
  const clusters = roots.map(balloon).sort((a, b) => b.radius - a.radius);
  // In rows. Of the possible row widths, the one that leaves the map biggest on the screen
  const least = 2 * (clusters[0]?.radius || 0);
  let best = null;
  for (let i = 1; i <= 24; i++) {
    const packed = pack(clusters, least * (1 + (i - 1) / 4));
    const size = Math.max(packed.width / aspect, packed.height);
    if (!best || size < best.size) best = { ...packed, size };
  }
  return best.positions;
}

function pack(clusters, width) {
  const positions = {};
  let used = 0;
  let x = 0, y = 0, rowHeight = 0;
  for (const c of clusters) {
    const size = 2 * c.radius;
    if (x > 0 && x + size > width) { x = 0; y += rowHeight; rowHeight = 0; }
    place(c, x + c.radius, y + c.radius, positions);
    x += size;
    used = Math.max(used, x);
    rowHeight = Math.max(rowHeight, size);
  }
  return { positions, width: used, height: y + rowHeight };
}

function place(circle, x, y, positions) {
  positions[circle.id] = { x, y };
  for (const k of circle.kids) place(k.circle, x + k.x, y + k.y, positions);
}

function balloon(node) {
  if (!node.children.length) return { id: node.id, radius: LEAF, kids: [] };
  const circles = spread(node.children.map(balloon));
  const biggest = Math.max(...circles.map((c) => c.radius));
  // Smallest ring where all the circles fit side by side
  const angle = (c, ring) => 2 * Math.asin(Math.min(1, c.radius / ring));
  const total = (ring) => circles.reduce((sum, c) => sum + angle(c, ring), 0);
  let low = biggest + CENTER;
  let high = low + circles.reduce((sum, c) => sum + c.radius, 0);
  if (total(low) > 2 * Math.PI) {
    for (let i = 0; i < 30; i++) {
      const mid = (low + high) / 2;
      if (total(mid) > 2 * Math.PI) low = mid; else high = mid;
    }
    low = high;
  }
  const ring = low;
  const gap = Math.max(0, 2 * Math.PI - total(ring)) / circles.length;
  let at = -Math.PI / 2 - angle(circles[0], ring) / 2;
  const kids = circles.map((circle) => {
    const a = angle(circle, ring);
    const middle = at + a / 2;
    at += a + gap;
    return { circle, x: Math.cos(middle) * ring, y: Math.sin(middle) * ring };
  });
  return { id: node.id, radius: ring + biggest, kids };
}

/** Alternate big and small circles, so the big ones do not end up on the same side. */
function spread(circles) {
  const small = [...circles].sort((a, b) => a.radius - b.radius);
  const big = small.splice(small.findIndex((c) => c.radius > LEAF) >>> 0);
  if (!big.length) return circles;
  const out = [];
  big.forEach((c, i) => {
    out.push(c, ...small.slice(Math.round((i * small.length) / big.length), Math.round(((i + 1) * small.length) / big.length)));
  });
  return out;
}
