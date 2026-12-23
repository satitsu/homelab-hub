import "./theme.css";
import App from "./App.svelte";
import { FONT_FAMILY, fontReady } from "./lib/font.js";

document.documentElement.style.setProperty("--pico-font-family-sans-serif", FONT_FAMILY);

fontReady().then(() => new App({ target: document.getElementById("app") }));
