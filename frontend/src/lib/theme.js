import { writable } from "svelte/store";

const KEY = "theme";

export const theme = writable(localStorage.getItem(KEY) === "light" ? "light" : "dark");

theme.subscribe((value) => {
  document.documentElement.dataset.theme = value;
});

export function toggleTheme() {
  theme.update((current) => {
    const next = current === "dark" ? "light" : "dark";
    localStorage.setItem(KEY, next);
    return next;
  });
}

// The maps are drawn on a canvas, which cannot read CSS variables. Nodes stay white in
// both themes because many brand logos are black.
const MAP_COLORS = {
  light: { label: "#334155", labelBackground: "#ffffff", labelWeight: "normal", portLabel: "#64748b", edge: "#cbd5e1", wifi: "#0284c7", border: "#94a3b8", online: "#16a34a", selected: "#2563eb" },
  dark: { label: "#ffffff", labelBackground: "#000000", labelWeight: 600, portLabel: "#d4d4d8", edge: "#71717a", wifi: "#38bdf8", border: "#a1a1aa", online: "#22c55e", selected: "#3b82f6" },
};

export const mapColors = (value) => MAP_COLORS[value];
