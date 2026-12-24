// The logos the user can choose from, and how an image of theirs becomes an icon.
import { DASHBOARD_ICONS, withSize } from "./deviceIcons.js";

const LISTS = [`${DASHBOARD_ICONS}/tree.json`, "https://raw.githubusercontent.com/homarr-labs/dashboard-icons/main/tree.json"];
let catalog = null;

async function download() {
  for (const url of LISTS) {
    try {
      const res = await fetch(url, { signal: AbortSignal.timeout(15000) });
      if (!res.ok) continue;
      const { svg = [], png = [] } = await res.json();
      const names = new Set(svg.map((f) => f.replace(/\.svg$/, "")));
      // Some logos only exist as PNG: those keep the extension in their name
      return [...names, ...png.filter((f) => !names.has(f.replace(/\.png$/, "")))].sort();
    } catch { /* try the next one */ }
  }
  throw new Error("No se ha podido descargar la lista de logos");
}

/** Names of every logo, downloaded the first time they are needed. */
export function loadCatalog() {
  catalog ||= download().catch((e) => { catalog = null; throw e; });
  return catalog;
}

export const normalize = (text) => text.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");

export const logoLabel = (name) => name.replace(/\.png$/, "").replace(/-/g, " ");

/** Logos with every word of the query, the ones that start with it first. */
export function searchLogos(names, query) {
  const words = normalize(query).split(/[\s_-]+/).filter(Boolean);
  if (!words.length) return [];
  const start = words.join("-");
  const rank = (n) => (n.replace(/\.png$/, "") === start ? 0 : n.startsWith(start) ? 1 : 2);
  return names.filter((n) => words.every((w) => n.includes(w))).sort((a, b) => rank(a) - rank(b));
}

const SIDE = 128;

function load(src) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.crossOrigin = "anonymous"; // without it the browser does not let us read the image
    const timer = setTimeout(() => { img.src = ""; reject(new Error("La imagen tarda demasiado en cargar")); }, 15000);
    img.onload = () => { clearTimeout(timer); resolve(img); };
    img.onerror = () => { clearTimeout(timer); reject(new Error("No se ha podido abrir la imagen")); };
    img.src = src;
  });
}

/** Any image, as a small square PNG that is stored with the device. */
async function toIcon(src) {
  const img = await load(src);
  if (!img.naturalWidth || !img.naturalHeight) throw new Error("La imagen no tiene tamaño");
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = SIDE;
  const ctx = canvas.getContext("2d");
  ctx.imageSmoothingQuality = "high";
  const scale = SIDE / Math.max(img.naturalWidth, img.naturalHeight);
  const w = img.naturalWidth * scale;
  const h = img.naturalHeight * scale;
  ctx.drawImage(img, (SIDE - w) / 2, (SIDE - h) / 2, w, h);
  return canvas.toDataURL("image/png");
}

export async function iconFromFile(file) {
  if (file.size > 10 * 1024 * 1024) throw new Error("La imagen pesa más de 10 MB");
  if (file.type === "image/svg+xml") {
    const svg = withSize(await file.text());
    if (!svg) throw new Error("No se ha podido abrir la imagen");
    return toIcon(svg);
  }
  const url = URL.createObjectURL(file);
  try {
    return await toIcon(url);
  } finally {
    URL.revokeObjectURL(url);
  }
}

export async function iconFromUrl(url) {
  try {
    return await toIcon(url);
  } catch {
    throw new Error("Esa web no deja usar la imagen directamente. Descárgala y súbela.");
  }
}
