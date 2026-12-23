import "@fontsource-variable/mona-sans";

// Bundled with the app, so it also works without internet access.
// Double quotes inside: Cytoscape silently rejects a font-family with single quotes.
export const FONT_FAMILY = '"Mona Sans Variable", system-ui, "Segoe UI", Roboto, sans-serif';

// The maps draw their labels on a canvas, which does not redraw when a font arrives late:
// wait for it before the first page, but never hold the app back for long.
export function fontReady() {
  const load = document.fonts?.load("16px 'Mona Sans Variable'").catch(() => {});
  return Promise.race([load, new Promise((resolve) => setTimeout(resolve, 1500))]);
}
