// Icons for LAN devices.
//
// Brand logos come from homarr-labs/dashboard-icons (the same set the inventory icon
// picker uses). Every device also has a generic fallback by role/type, drawn inline,
// so the map works offline and when a brand has no logo.

import { DRAWINGS } from "./drawings.js";
import { svgData } from "./svg.js";

export const DASHBOARD_ICONS = "https://cdn.jsdelivr.net/gh/homarr-labs/dashboard-icons";

/** Logo URL from its name; "name.png" for the ones that only exist as PNG. */
export const logoUrl = (name) => name.endsWith(".png") ? `${DASHBOARD_ICONS}/png/${name}` : `${DASHBOARD_ICONS}/svg/${name}.svg`;

// Vendor text (from the MAC OUI, UniFi or Technitium) -> dashboard-icons slug.
// Order matters: the first pattern that matches wins.
const VENDOR_ICONS = [
  [/synology/i, "synology"],
  [/ubiquiti|unifi/i, "ubiquiti"],
  [/mikrotik|routerboard/i, "mikrotik"],
  [/netgear/i, "netgear"],
  [/tp-?link/i, "tp-link"],
  [/raspberry/i, "raspberry-pi"],
  [/apple/i, "apple"],
  [/samsung/i, "samsung"],
  [/google|nest labs/i, "google"],
  [/amazon/i, "amazon"],
  [/sonos/i, "sonos"],
  [/hewlett|\bhp\b|hp inc/i, "hp"],
  [/lenovo/i, "lenovo"],
  [/dell/i, "dell"],
  [/intel/i, "intel"],
  [/asustek|\basus\b/i, "asus"],
  [/xiaomi/i, "xiaomi"],
  [/philips|signify/i, "philips-hue"],
  [/espressif/i, "esphome"],
  [/shelly|allterco/i, "shelly"],
  [/nvidia/i, "nvidia"],
  [/microsoft/i, "microsoft"],
  [/nintendo/i, "nintendo-switch"],
  [/sony/i, "playstation"],
  [/reolink/i, "reolink"],
  [/proxmox/i, "proxmox"],
  [/qnap/i, "qnap"],
  [/home assistant|nabu casa/i, "home-assistant"],
  [/roku/i, "roku"],
  [/brother/i, "brother"],
  [/epson/i, "epson"],
  [/canon/i, "canon"],
  [/zte/i, "zte"],
  [/huawei/i, "huawei"],
];

// Hostname hints for devices whose vendor says little (VMs, random MACs...).
export const HOSTNAME_ICONS = [
  [/proxmox|pve/i, "proxmox"],
  [/unraid/i, "unraid"],
  [/truenas/i, "truenas"],
  [/home-?assistant|hass/i, "home-assistant"],
  [/synology|diskstation|\bds\d{3}/i, "synology"],
  [/iphone|ipad|macbook|imac/i, "apple"],
  [/android|pixel/i, "android"],
  [/chromecast/i, "chromecast"],
  [/esp(home)?[-_]/i, "esphome"],
  [/shelly/i, "shelly"],
  [/docker/i, "docker"],
];

const GENERIC = {
  router: svgData('<rect x="2" y="13" width="20" height="7" rx="2"/><path d="M6 17h.01M10 17h.01"/><path d="M8.5 9.5a5 5 0 0 1 7 0M6 7a8.5 8.5 0 0 1 12 0"/><path d="M12 13v-1"/>', "#1d4ed8"),
  switch: svgData('<rect x="2" y="7" width="20" height="10" rx="2"/><path d="M6 12h.01M9 12h.01M12 12h.01M15 12h.01M18 12h.01"/>', "#0f766e"),
  ap: svgData('<circle cx="12" cy="15" r="2"/><path d="M8.5 11.5a5 5 0 0 1 7 0M5.5 8.5a9 9 0 0 1 13 0"/>', "#7c3aed"),
  nas: svgData('<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M8 7h8M8 11h8M8 15h3"/>', "#475569"),
  server: svgData('<rect x="3" y="4" width="18" height="7" rx="1.5"/><rect x="3" y="13" width="18" height="7" rx="1.5"/><path d="M7 7.5h.01M7 16.5h.01"/>', "#475569"),
  phone: svgData('<rect x="7" y="2" width="10" height="20" rx="2"/><path d="M11 18h2"/>', "#475569"),
  tv: svgData('<rect x="2" y="5" width="20" height="13" rx="2"/><path d="M8 21h8"/>', "#475569"),
  printer: svgData('<path d="M6 9V3h12v6"/><rect x="3" y="9" width="18" height="8" rx="2"/><path d="M6 14h12v7H6z"/>', "#475569"),
  host: svgData('<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>', "#475569"),
  unplaced: svgData('<circle cx="12" cy="12" r="9"/><path d="M9.5 9a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .9-1 1.6V14M12 17h.01"/>', "#b45309"),
};

const TYPE_HINTS = [
  [/nas|diskstation|storage/i, "nas"],
  [/server|proxmox|pve|unraid|truenas/i, "server"],
  [/phone|iphone|android|pixel|galaxy/i, "phone"],
  [/tv|chromecast|roku|shield|webos|bravia/i, "tv"],
  [/print|epson|brother|canon/i, "printer"],
];

export function genericIcon(device) {
  if (device.role && device.role !== "host" && GENERIC[device.role]) return GENERIC[device.role];
  const text = `${device.device_type || ""} ${device.hostname || ""} ${device.alias || ""}`;
  for (const [re, key] of TYPE_HINTS) if (re.test(text)) return GENERIC[key];
  return GENERIC.host;
}

export const UNPLACED_ICON = GENERIC.unplaced;

/** Drawings the user can choose, besides the ones used automatically. */
export const CHOICES = [
  { key: "router", label: "Router", src: GENERIC.router },
  { key: "switch", label: "Switch", src: GENERIC.switch },
  { key: "ap", label: "Punto de acceso", words: "wifi antena", src: GENERIC.ap },
  { key: "nas", label: "NAS", words: "almacenamiento", src: GENERIC.nas },
  { key: "server", label: "Servidor", src: GENERIC.server },
  ...DRAWINGS,
];

/** URL of an icon chosen by the user: "generic:<key>", an image, or a dashboard-icons name. */
export function chosenIconUrl(icon) {
  if (/^(https?:|data:)/i.test(icon)) return icon;
  if (icon.startsWith("generic:")) return CHOICES.find((c) => `generic:${c.key}` === icon)?.src || null;
  return logoUrl(icon);
}

/** The icon the user chose for a device, on its LAN side or on its virtual one. */
export const ownIcon = (device) => (device.icon || device.virt?.icon || "").trim();

/** Brand logo URL for a device, or null. A user-set icon always wins. */
export function brandIcon(device) {
  const icon = ownIcon(device);
  if (icon) return chosenIconUrl(icon);
  const names = `${device.alias || ""} ${device.hostname || ""}`;
  for (const [re, slug] of HOSTNAME_ICONS) if (re.test(names)) return logoUrl(slug);
  const vendor = device.vendor || "";
  for (const [re, slug] of VENDOR_ICONS) if (re.test(vendor)) return logoUrl(slug);
  return null;
}

// The maps draw a logo without its own size (only a viewBox) small and in a corner, and
// stretch the ones that are not square: make it a square with a size, inline.
export function withSize(svg) {
  const root = new DOMParser().parseFromString(svg, "image/svg+xml").documentElement;
  if (root.nodeName !== "svg") return null;
  const box = (root.getAttribute("viewBox") || "").trim().split(/[\s,]+/).map(Number);
  const w = box[2] || parseFloat(root.getAttribute("width"));
  const h = box[3] || parseFloat(root.getAttribute("height"));
  if (!w || !h) return null;
  const side = Math.max(w, h);
  root.setAttribute("viewBox", `${(box[0] || 0) - (side - w) / 2} ${(box[1] || 0) - (side - h) / 2} ${side} ${side}`);
  root.setAttribute("width", "128");
  root.setAttribute("height", "128");
  return "data:image/svg+xml;utf8," + encodeURIComponent(new XMLSerializer().serializeToString(root));
}

function loads(url) {
  return new Promise((resolve) => {
    const img = new Image();
    const timer = setTimeout(() => resolve(null), 5000);
    img.onload = () => { clearTimeout(timer); resolve(url); };
    img.onerror = () => { clearTimeout(timer); resolve(null); };
    img.src = url;
  });
}

async function resolveImage(url) {
  if (url.startsWith(`${DASHBOARD_ICONS}/svg/`)) {
    try {
      const res = await fetch(url, { signal: AbortSignal.timeout(5000) });
      if (!res.ok) return null;
      const sized = withSize(await res.text());
      if (sized) return sized;
    } catch {
      return null;
    }
  }
  return loads(url);
}

const imageCache = new Map();

/** Resolve to an image ready to draw, or null if the URL does not load. Cached per URL. */
export function probeImage(url) {
  if (!url) return Promise.resolve(null);
  if (!imageCache.has(url)) imageCache.set(url, resolveImage(url));
  return imageCache.get(url);
}
