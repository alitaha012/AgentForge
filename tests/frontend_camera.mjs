// Camera awareness C1: consent, switch, indicator, releasing the camera.
import fs from "node:fs";
import { JSDOM } from "jsdom";
const ROOT = process.argv[2] || "frontend";
let pass = 0, fail = 0;
function check(what, got, want) {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (ok) { pass++; console.log(`  [PASS] ${what}`); }
  else { fail++; console.log(`  [FAIL] ${what}\n         want ${JSON.stringify(want)}\n          got ${JSON.stringify(got)}`); }
}
const tick = (ms = 15) => new Promise(r => setTimeout(r, ms));

function boot() {
  const dom = new JSDOM(`<!doctype html><button id="rail-acct">a</button><div id="acct-menu"><button id="acct-add">add</button></div>`,
    { url: "http://localhost", runScripts: "dangerously", pretendToBeVisual: true });
  const { window } = dom;
  const w = { calls: [], tracks: [], fail: null };
  window.navigator.mediaDevices = {
    getUserMedia: async (c) => {
      w.calls.push(c);
      if (w.fail) { const e = new Error("x"); e.name = w.fail; throw e; }
      const listeners = {};
      const t = { stopped: false, stop() { this.stopped = true; }, addEventListener(n, f) { listeners[n] = f; }, end() { listeners.ended && listeners.ended(); } };
      w.tracks.push(t);
      return { getTracks: () => [t], getVideoTracks: () => [t] };
    },
  };
  const s = window.document.createElement("script");
  s.textContent = fs.readFileSync(`${ROOT}/js/features/camera.js`, "utf8") + "\nwindow.CAM = CAM; window.camToggle = camToggle; window.camStop = camStop;";
  window.document.body.appendChild(s);
  return { window, doc: window.document, w };
}
const pill = (d) => d.getElementById("cam-pill");
const dialog = (d) => d.querySelector(".cam-scrim [role=dialog]");
const btn = (d, label) => [...d.querySelectorAll("button")].find(b => b.textContent === label);

console.log("\n-- default state");
{
  const { window, doc, w } = boot();
  check("off by default", window.CAM.state, "off");
  check("the camera is not opened at load", w.calls.length, 0);
  check("no indicator while off", pill(doc), null);
  const row = doc.getElementById("acct-camera");
  check("the account menu has a camera row", row && row.textContent, "Camera awareness…");
  check("the row sits after the existing rows", doc.getElementById("acct-add").nextElementSibling.id, "acct-camera");
}

console.log("\n-- consent comes first");
{
  const { window, doc, w } = boot();
  doc.getElementById("acct-camera").click();
  check("clicking the row asks first", !!dialog(doc), true);
  check("the camera is still not opened", w.calls.length, 0);
  const text = dialog(doc).textContent;
  check("it says the picture stays in the browser", text.includes("stays in this browser"), true);
  check("it says nothing is recorded", text.includes("Nothing is recorded"), true);
  check("it says it can be wrong", text.includes("can be wrong"), true);
  check("it warns against employees and students", text.includes("employees or students"), true);
  check("the dialog is modal and labelled", [dialog(doc).getAttribute("aria-modal"), dialog(doc).getAttribute("aria-labelledby")], ["true", "cam-title"]);
  check("focus starts on the main button", doc.activeElement.textContent, "Turn on camera");
  btn(doc, "Not now").click();
  check("Not now closes it", dialog(doc), null);
  check("and nothing was opened", [w.calls.length, window.CAM.state], [0, "off"]);
  doc.getElementById("acct-camera").click();
  dialog(doc).dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
  check("Escape closes it", dialog(doc), null);
  check("still nothing opened", w.calls.length, 0);
}

console.log("\n-- turning it on and off");
{
  const { window, doc, w } = boot();
  doc.getElementById("acct-camera").click();
  btn(doc, "Turn on camera").click();
  await tick();
  check("the dialog closes", dialog(doc), null);
  check("state is on", window.CAM.state, "on");
  check("video only, no microphone", w.calls[0].audio, false);
  check("a small, front-facing picture is asked for", [w.calls[0].video.width.ideal, w.calls[0].video.facingMode.ideal], [640, "user"]);
  check("the indicator is shown", !!pill(doc), true);
  check("it says the camera is on", pill(doc).textContent.includes("Camera on"), true);
  check("it says only notes are shared", pill(doc).textContent.includes("only notes are shared"), true);
  check("it is announced politely", [pill(doc).getAttribute("role"), pill(doc).getAttribute("aria-live")], ["status", "polite"]);
  check("the menu row now says turn off", doc.getElementById("acct-camera").textContent, "Camera on · turn off");
  btn(doc, "Stop").click();
  check("Stop switches it off", window.CAM.state, "off");
  check("every track was stopped", w.tracks.every(t => t.stopped), true);
  check("the stream is let go", window.CAM.stream, null);
  check("the indicator is gone", pill(doc), null);
  check("the menu row is back", doc.getElementById("acct-camera").textContent, "Camera awareness…");
  doc.getElementById("acct-camera").click();
  check("turning on again in the same session does not ask again", dialog(doc), null);
  await tick();
  check("it comes back on", window.CAM.state, "on");
  doc.getElementById("acct-camera").click();
  check("the menu row also turns it off", window.CAM.state, "off");
  check("and releases the new track", w.tracks[1].stopped, true);
}

console.log("\n-- reload and page leave");
{
  const { window, doc, w } = boot();
  doc.getElementById("acct-camera").click(); btn(doc, "Turn on camera").click(); await tick();
  window.dispatchEvent(new window.Event("pagehide"));
  check("leaving the page releases the camera", [window.CAM.state, w.tracks[0].stopped], ["off", true]);
  const again = boot();
  check("a fresh page is off and has not agreed", [again.window.CAM.state, again.window.CAM.agreed], ["off", false]);
}

console.log("\n-- when it goes wrong");
{
  const cases = [
    ["NotAllowedError", "did not allow the camera"],
    ["NotFoundError", "No camera was found"],
    ["NotReadableError", "busy or not responding"],
  ];
  for (const [name, part] of cases) {
    const { window, doc, w } = boot();
    w.fail = name;
    doc.getElementById("acct-camera").click(); btn(doc, "Turn on camera").click(); await tick();
    check(`${name}: state is error`, window.CAM.state, "error");
    check(`${name}: the message says what to do`, pill(doc).textContent.includes(part), true);
    check(`${name}: no stream is kept`, window.CAM.stream, null);
    btn(doc, "OK").click();
    check(`${name}: OK clears the message`, [pill(doc), window.CAM.state], [null, "off"]);
  }
  const { window, doc, w } = boot();
  doc.getElementById("acct-camera").click(); btn(doc, "Turn on camera").click(); await tick();
  w.tracks[0].end();
  check("an unplugged or revoked camera switches it off", window.CAM.state, "off");
  check("and says so", pill(doc).textContent.includes("camera stopped"), true);
  const nm = boot();
  nm.window.navigator.mediaDevices = undefined;
  nm.doc.getElementById("acct-camera").click(); btn(nm.doc, "Turn on camera").click(); await tick();
  check("a browser without camera access explains why", pill(nm.doc).textContent.includes("localhost or https"), true);
}

console.log("\n-- stopped while the browser prompt is open");
{
  const { window, doc, w } = boot();
  let release;
  window.navigator.mediaDevices.getUserMedia = () => new Promise(res => { release = () => {
    const t = { stopped: false, stop() { this.stopped = true; }, addEventListener() {} }; w.tracks.push(t);
    res({ getTracks: () => [t], getVideoTracks: () => [t] }); }; });
  doc.getElementById("acct-camera").click(); btn(doc, "Turn on camera").click(); await tick();
  check("it shows waiting", window.CAM.state, "asking");
  btn(doc, "Stop").click();
  release(); await tick();
  check("a stream that arrives after Stop is released at once", [window.CAM.state, w.tracks[0].stopped], ["off", true]);
}

console.log("\n-- the stylesheet and page wiring");
{
  const css = fs.readFileSync(`${ROOT}/styles/camera.css`, "utf8");
  check("only design tokens for colour (no hex)", /#[0-9a-fA-F]{3,6}\b/.test(css), false);
  check("motion respects reduced-motion", css.includes("prefers-reduced-motion: no-preference"), true);
  check("touch targets grow on small screens", css.includes("min-height: 44px"), true);
  const html = fs.readFileSync(`${ROOT}/index.html`, "utf8");
  check("the page loads the script", html.includes("/static/js/features/camera.js"), true);
  check("the page loads the stylesheet", html.includes("/static/styles/camera.css"), true);
  check("camera.js loads after voiceid.js (menu order)", html.indexOf("features/camera.js") > html.indexOf("features/voiceid.js"), true);
}

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
