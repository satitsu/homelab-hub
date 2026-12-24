// Icons for the virtualization map: the operating system's logo for VMs and LXC, the
// application's for containers. Same logo set as deviceIcons.js, with a drawn fallback.
import { HOSTNAME_ICONS, brandIcon, chosenIconUrl, genericIcon, logoUrl, ownIcon, probeImage } from "./deviceIcons.js";
import { svgData } from "./svg.js";

const OS_ICONS = {
  debian: "debian-linux", ubuntu: "ubuntu-linux", alpine: "alpine-linux", arch: "arch-linux", archlinux: "arch-linux",
  fedora: "fedora", centos: "centos", nixos: "nixos", gentoo: "gentoo-linux", devuan: "devuan",
  opensuse: "opensuse", "opensuse-leap": "opensuse", "opensuse-tumbleweed": "opensuse",
  rocky: "rocky-linux", almalinux: "alma-linux", rhel: "redhat-linux", kali: "kali-linux", linuxmint: "linux-mint",
  manjaro: "manjaro-linux", openwrt: "openwrt", haos: "home-assistant", windows: "microsoft-windows",
  proxmox: "proxmox", unraid: "unraid", synology: "synology", docker: "docker", raspbian: "raspberry-pi",
};

// Images whose name is not the slug of their logo.
const IMAGE_ICONS = {
  postgres: "postgresql", mongo: "mongodb", "pms-docker": "plex", "portainer-ce": "portainer", "portainer-ee": "portainer",
  "portainer-agent": "portainer", "home-assistant": "home-assistant", "nginx-proxy-manager": "nginx-proxy-manager",
  server: null, "immich-server": "immich", "immich-machine-learning": "immich", "docker-socket-proxy": "docker",
  "eclipse-mosquitto": "mosquitto", "homelab-hub-lan": "docker", valkey: "valkey", pgvecto: "postgresql",
};

export const KIND_LABELS = { host: "servidor", vm: "VM", lxc: "LXC", oci: "OCI", docker: "Docker" };
export const STATUS_LABELS = { running: "en marcha", paused: "en pausa", stopped: "parado", unknown: "sin datos" };

const GENERIC = {
  host: svgData('<rect x="3" y="4" width="18" height="7" rx="1.5"/><rect x="3" y="13" width="18" height="7" rx="1.5"/><path d="M7 7.5h.01M7 16.5h.01"/>', "#475569"),
  vm: svgData('<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/>', "#1d4ed8"),
  lxc: svgData('<path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z"/><path d="M4 7.5l8 4.5 8-4.5M12 12v9"/>', "#0f766e"),
  docker: svgData('<path d="M3 12h18c0 5-4 8-9 8s-9-3-9-8z"/><path d="M6 9h3v3H6zM9 9h3v3H9zM12 9h3v3h-3zM9 6h3v3H9z"/>', "#0369a1"),
};
GENERIC.oci = GENERIC.lxc;

export const virtGenericIcon = (node) => GENERIC[node.kind] || GENERIC.vm;

/** Slugs worth trying for a container: from its image, then from its name. */
function appSlugs(node) {
  const out = [];
  const clean = (s) => s.toLowerCase().replace(/[_. ]+/g, "-").replace(/^docker-|-docker$/g, "");
  const path = (node.image || "").split("@")[0].replace(/:[^/:]*$/, "").split("/");
  const image = path[path.length - 1];
  if (image && !image.startsWith("sha256")) {
    if (image in IMAGE_ICONS) out.push(IMAGE_ICONS[image]);
    out.push(clean(image));
    if (path.length > 1) out.push(clean(path[path.length - 2])); // vaultwarden/server
  }
  const name = clean(node.name || "");
  out.push(name, name.replace(/-\d+$/, ""), name.split("-").find((part) => part.length > 3) || "");
  const generic = new Set(["server", "library", "linuxserver", "app", "web", "db", "api", "worker", "homelab", ""]);
  return [...new Set(out)].filter((s) => s && !generic.has(s) && /^[a-z0-9-]+$/.test(s));
}

/** Logo URLs to try, best first. An icon chosen by the user always wins. */
export function virtIconCandidates(node) {
  const own = (node.icon || "").trim();
  if (own) return [chosenIconUrl(own)];
  const out = [];
  if (node.kind === "docker" || node.kind === "oci") {
    if (/^https?:/.test(node.icon_url || "")) out.push(node.icon_url);
    out.push(...appSlugs(node).map(logoUrl));
  }
  const known = OS_ICONS[node.os];
  if (known) out.push(logoUrl(known));
  else if (node.kind !== "docker") {
    // Only "Linux" is known (VM without guest agent): its name may tell more
    const hint = HOSTNAME_ICONS.find(([re]) => re.test(`${node.alias || ""} ${node.name}`));
    if (hint) out.push(logoUrl(hint[1]));
    if (node.kind !== "host") out.push(...appSlugs(node).map(logoUrl));
  }
  if (node.kind === "docker") out.push(logoUrl("docker"));
  return out;
}

/** First logo that loads, or the drawn one. */
export async function resolveVirtIcon(node) {
  for (const url of virtIconCandidates(node)) {
    const ok = await probeImage(url);
    if (ok) return ok;
  }
  return virtGenericIcon(node);
}

/** The icon of a LAN device: a virtual machine or container takes the one of its system or application. */
export async function resolveDeviceIcon(device) {
  if (device.virt && device.role === "host" && !ownIcon(device)) return resolveVirtIcon({ ...device.virt, alias: device.alias });
  return (await probeImage(brandIcon(device))) || genericIcon(device);
}
