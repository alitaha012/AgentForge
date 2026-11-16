/* Two helpers used everywhere: find an element, escape text. */

const $ = (id) => document.getElementById(id);

const esc = (s) => (s ?? "").toString().replace(/[&<>]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;"}[c]));
