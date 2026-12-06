let recorder = null, recChunks = [], recStart = 0, recTimer = null;

let voiceReady = null;

async function micSupported() {
  if (voiceReady !== null) return voiceReady;
  // Only a real answer is kept. A 401 (signed out) or a network error must
  // not stick, or voice stays "unavailable" after the person signs in.
  try {
    const res = await api("/api/voice");
    const s = await res.json();
    if (res.ok && s && typeof s.available === "boolean") {
      voiceReady = s;
      return s;
    }
  } catch {}
  return { available: false, install: "Voice input is unavailable." };
}

function micLabel(text) {
  $("mic").title = text;
}

async function toggleRecording() {
  const btn = $("mic");
  if (recorder && recorder.state === "recording") {
    recorder.stop();
    return;
  }
  if (typeof vgLoad === "function" && !VG.loaded) await vgLoad();
  if (dictSupported()) { dictToggle(); return; }
  const status = await micSupported();
  if (!status.available) {
    bubble("system", status.install || "Voice input is not set up.");
    return;
  }
  if (!navigator.mediaDevices?.getUserMedia) {
    bubble("system", "This browser will not give the page a microphone. "
                   + "On Chrome that usually means the page is not on "
                   + "localhost or https.");
    return;
  }

  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
  } catch (e) {
    bubble("system", e.name === "NotAllowedError"
      ? "Microphone permission was refused. Allow it in the browser's "
        + "address bar, then press the button again."
      : "No microphone was found.");
    return;
  }

  recChunks = [];


  recorder = new MediaRecorder(stream);
  recorder.ondataavailable = (e) => { if (e.data.size) recChunks.push(e.data); };
  recorder.onstop = async () => {
    stream.getTracks().forEach(t => t.stop());
    clearInterval(recTimer);
    btn.classList.remove("rec");
    const secs = (Date.now() - recStart) / 1000;
    if (secs < 0.4 || !recChunks.length) {
      micLabel("Record a message");
      return;
    }
    btn.classList.add("busy"); btn.disabled = true;
    micLabel("Transcribing…");
    try {
      const blob = new Blob(recChunks, { type: recorder.mimeType });
      const body = new FormData();
      body.append("clip", blob, "clip." + (
        recorder.mimeType.includes("mp4") ? "mp4" : "webm"));
      if (typeof VG !== "undefined" && VG.on) body.append("verify", "1");
      const out = await (await api("/api/voice",
                                   { method: "POST", body })).json();
      const refused = typeof vgRefusal === "function" ? vgRefusal(out) : "";
      if (refused) {
        bubble("system", refused);
      } else if (!out.text) {
        bubble("system", "Nothing was heard in that recording.");
      } else {


        const box = $("input");
        box.value = (box.value ? box.value.trimEnd() + " " : "") + out.text;
        box.focus();
        box.dispatchEvent(new Event("input"));
      }
    } catch (e) {
      bubble("system", e.message || "Could not transcribe that recording.");
    } finally {
      btn.classList.remove("busy"); btn.disabled = false;
      micLabel("Record a message");
    }
  };

  recorder.start();
  recStart = Date.now();
  btn.classList.add("rec");
  recTimer = setInterval(() => {
    const s = Math.floor((Date.now() - recStart) / 1000);
    micLabel(`Recording ${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`
             + " — press to stop");
    if (s >= 120 && recorder?.state === "recording") recorder.stop();
  }, 500);
}
