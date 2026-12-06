let dictOn = false;
let dictListener = null;
let dictBase = "";
let dictLang = "";

function dictSupported() {
  if (typeof VG !== "undefined" && VG.on) return false;
  return typeof window !== "undefined"
      && !!(window.SpeechRecognition || window.webkitSpeechRecognition);
}

function dictLanguage() {
  if (dictLang) return dictLang;
  const cfg = (voiceReady && voiceReady.live) || {};
  return cfg.lang || (navigator.language || "en-US");
}

function dictWrite(final, interim) {
  const box = $("input");
  if (!box) return;
  const joined = (dictBase + final + interim).replace(/\s+/g, " ").trimStart();
  box.value = joined;
  box.dispatchEvent(new Event("input"));
  box.scrollTop = box.scrollHeight;
}

function dictIdle() {
  dictOn = false;
  const btn = $("mic");
  if (btn) { btn.classList.remove("rec"); btn.setAttribute("aria-pressed", "false"); }
  micLabel(dictLabel());
}

async function dictStart() {
  if (!dictSupported()) return false;
  const box = $("input");
  dictBase = box && box.value ? box.value.trimEnd() + " " : "";

  dictListener = createBrowserListener({
    lang: dictLanguage(),
    onText: ({ final, interim }) => dictWrite(final, interim),
    onError: (code) => {
      if (code === "not-allowed" || code === "service-not-allowed") {
        bubble("system", "Microphone permission was refused. Allow it in the "
                       + "browser's address bar, then press the button again.");
      } else {
        bubble("system", "Dictation stopped: " + code);
      }
      dictStop();
    },
    onEnd: dictIdle,
  });

  if (!(await dictListener.start())) { dictListener = null; return false; }
  dictOn = true;
  const btn = $("mic");
  if (btn) { btn.classList.add("rec"); btn.setAttribute("aria-pressed", "true"); }
  micLabel(dictListener.local
    ? "Listening on this device — press to stop"
    : "Listening — press to stop");
  return true;
}

function dictStop() {
  dictOn = false;
  if (dictListener) { dictListener.stop(); dictListener = null; }
  const box = $("input");
  if (box && box.value !== box.value.trimEnd()) {
    box.value = box.value.trimEnd();
    box.dispatchEvent(new Event("input"));
  }
  dictIdle();
}

function dictLabel() {
  if (!dictSupported()) return "Record a message";
  return listenerLocal[dictLanguage()]
    ? "Dictate — words appear as you speak, on this machine"
    : "Dictate — words appear as you speak";
}

function dictToggle() {
  if (dictOn) { dictStop(); return true; }
  dictStart();
  return true;
}
