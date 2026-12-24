// A Wi-Fi client has "network · band" where a wired one has its switch port.
export function isWifiPort(port) {
  return /\bGHz$/.test(port || "");
}

export function signalLabel(dbm) {
  if (dbm >= -60) return "muy buena";
  if (dbm >= -67) return "buena";
  if (dbm >= -75) return "justa";
  return "débil";
}
