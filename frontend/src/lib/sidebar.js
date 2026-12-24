import { tick } from "svelte";
import { writable } from "svelte/store";

const KEY = "sidebarCollapsed";

export const sidebarCollapsed = writable(localStorage.getItem(KEY) === "1");

export function setSidebarCollapsed(value) {
  localStorage.setItem(KEY, value ? "1" : "0");
  sidebarCollapsed.set(value);
}

/**
 * Give a map the room that folding the sidebar frees: a map that was showing everything is
 * fitted again, one the user has zoomed into keeps its zoom and its centre.
 * Returns the function that stops following.
 */
export function followSidebar(getCy) {
  let started = false;
  const unsubscribe = sidebarCollapsed.subscribe(async () => {
    const cy = started && getCy();
    if (!cy) return;
    const width = cy.width();
    const view = cy.extent();
    const box = cy.elements().boundingBox();
    const allVisible = box.x1 >= view.x1 && box.x2 <= view.x2 && box.y1 >= view.y1 && box.y2 <= view.y2;
    await tick();
    if (getCy() !== cy) return;
    cy.resize();
    if (allVisible) cy.fit(undefined, 30);
    else cy.panBy({ x: (cy.width() - width) / 2, y: 0 });
  });
  started = true;
  return unsubscribe;
}
