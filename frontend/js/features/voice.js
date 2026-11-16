/* ===== dictation =========================================================
   Record in the browser, transcribe on the machine. The text lands in the
   message box rather than being sent: a transcript is a draft, and the
   person should see what was heard before it goes anywhere. */
let recorder = null, recChunks = [], recStart = 0, recTimer = null;

let voiceReady = null;          // null = not asked yet

async function micSupported() {
  if (voiceReady !== null) return voiceReady;
  try {
    const s = await (await api("/api/voice")).json();
    voiceReady = s;
  } catch {
    voiceReady = { available: false, install: "Voice input is unavailable." };
  }
  return voiceReady;
}

function micLabel(text) {
  $("mic").title = text;
}

async function toggleRecording() {
  const btn = $("mic");
  if (recorder && recorder.state === "recording") {
    recorder.stop();                       // onstop does the upload
    return;
  }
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
  // Let the browser pick the container it actually supports: Chrome gives
  // webm/opus, Safari mp4/aac. The backend decodes whatever arrives.
  recorder = new MediaRecorder(stream);
  recorder.ondataavailable = (e) => { if (e.data.size) recChunks.push(e.data); };
  recorder.onstop = async () => {
    stream.getTracks().forEach(t => t.stop());   // release the mic light
    clearInterval(recTimer);
    btn.classList.remove("rec");
    const secs = (Date.now() - recStart) / 1000;
    if (secs < 0.4 || !recChunks.length) {
      micLabel("Record a message");
      return;                                    // a stray click, not speech
    }
    btn.classList.add("busy"); btn.disabled = true;
    micLabel("Transcribing…");
    try {
      const blob = new Blob(recChunks, { type: recorder.mimeType });
      const body = new FormData();
      body.append("clip", blob, "clip." + (
        recorder.mimeType.includes("mp4") ? "mp4" : "webm"));
      const out = await (await api("/api/voice",
                                   { method: "POST", body })).json();
      if (!out.text) {
        bubble("system", "Nothing was heard in that recording.");
      } else {
        // Append rather than replace: a person may have typed something
        // already, and losing it to a dictation would be unforgivable.
        const box = $("input");
        box.value = (box.value ? box.value.trimEnd() + " " : "") + out.text;
        box.focus();
        box.dispatchEvent(new Event("input"));   // let the autosize run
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
