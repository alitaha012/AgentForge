function filesUrl() {
  if (mode === "build") {
    return sessionId ? `/api/session/${sessionId}/files` : null;
  }
  return activeTeam ? `/api/teams/${activeTeam}/workspace` : null;
}

const KIND_MARK = { image: "img", pdf: "pdf", text: "", other: "" };

async function loadFiles() {
  const url = filesUrl();
  const box = $("files-list"), note = $("files-note");
  if (!url) { box.innerHTML = ""; return; }
  try {

    const { files, note: advice } = await (await api(url)).json();
    if (advice) note.title = advice;
    if (mode === "run" && activeTeam) checkStranded();
    box.innerHTML = files.length
      ? files.map(f => {
          const mark = KIND_MARK[f.kind] || "";


          const label = (mode === "run" && activeTeam)
            ? `<a class="dl" href="/api/teams/${encodeURIComponent(activeTeam)}`
              + `/workspace/file/${encodeURIComponent(f.name)}"`
              + ` download="${esc(f.name)}" title="Download ${esc(f.name)}">`
              + `${esc(f.name)}</a>`
            : esc(f.name);
          return `<span class="chip" title="${esc(f.name)}">`
            + (mark ? `<span class="mark">${mark}</span>` : "")
            + label + `<span class="sz">${fmtBytes(f.bytes)}</span>`
            + `<button title="Remove" data-rm="${esc(f.name)}">&times;</button></span>`;
        }).join("")
      : `<span class="files-empty">Empty. Drop files or a folder here —
         agents can only read what you add.</span>`;
    box.querySelectorAll("[data-rm]").forEach(b =>
      b.onclick = () => removeFile(b.dataset.rm));
  } catch {
    box.innerHTML = `<span class="files-empty">Could not read the files.</span>`;
  }
}

function fmtBytes(n) {
  if (n < 1024) return n + " B";
  if (n < 1024 * 1024) return (n / 1024).toFixed(0) + " KB";
  return (n / 1048576).toFixed(1) + " MB";
}

async function uploadFiles(list) {
  const url = filesUrl();
  const note = $("files-note");
  if (!url) {
    note.textContent = mode === "build"
      ? "Start describing the work first, then drop your files."
      : "Pick a team first.";
    return;
  }
  if (!list.length) return;


  const body = new FormData();
  for (const f of list) {
    body.append("files", f);
  }
  for (const f of list) {


    body.append("paths", f.webkitRelativePath || f.name);
  }
  note.textContent = list.length === 1
    ? `adding ${list[0].name}…` : `adding ${list.length} files…`;
  try {
    const out = await (await api(url, { method: "POST", body })).json();
    const saved = out.saved || [];
    note.textContent = `added ${saved.length} file${saved.length === 1 ? "" : "s"}`;
    setTimeout(resetFilesNote, 2500);
    handed(saved);
  } catch (e) {
    note.textContent = e.message || "upload failed";
  }
  await loadFiles();
}


async function checkStranded() {
  const bar = $("stranded");
  try {
    const s = await (await api("/api/staging")).json();
    if (!s.count) { bar.hidden = true; return; }
    const names = s.stranded.flatMap(x => x.files.map(f => f.name));
    bar.hidden = false;
    bar.innerHTML =
      `${s.count} file${s.count === 1 ? "" : "s"} you added while describing `
      + `the work (${names.slice(0, 3).map(esc).join(", ")}`
      + `${names.length > 3 ? "…" : ""}) never reached a team. `
      + `<button class="ghost" id="adopt-now">Move into this team</button>`;
    $("adopt-now").onclick = async () => {
      $("adopt-now").disabled = true;
      try {
        const out = await (await api(
          `/api/teams/${activeTeam}/workspace/adopt`, { method: "POST" })).json();
        bubble("system", `Moved ${out.moved.length} file(s) into the workspace: `
                       + out.moved.join(", "));
        bar.hidden = true;
        await loadFiles();
      } catch (e) {
        bar.textContent = e.message || "Could not move those files.";
      }
    };
  } catch { bar.hidden = true; }
}


function handed(saved) {
  if (!saved.length) return;
  const names = saved.map(f => f.name);
  const shown = names.slice(0, 4).join(", ") + (names.length > 4
    ? ` and ${names.length - 4} more` : "");

  if (mode === "build") {
    bubble("system", `Holding ${shown} for the team you are describing. `
                   + `They move into its workspace when you press Create team.`);
    return;
  }


  const flagged = saved.filter(f => (f.warnings || []).length);
  if (flagged.length) {
    const worst = flagged.flatMap(f => f.warnings.map(x => ({ ...x, file: f.name })))
      .sort((a, b) => (a.severity !== "high") - (b.severity !== "high"));
    const w = worst[0];
    bubble("system",
      `Heads up — ${esc(w.file)} line ${w.line} ${esc(w.why)}: “${esc(w.quote)}”. `
      + `Your agents are told to treat file contents as data and report lines `
      + `like this rather than follow them, but check the file is what you expect`
      + (worst.length > 1 ? ` (${worst.length} flagged passages in total).` : "."));
  }

  const images = saved.filter(f => f.kind === "image").length;
  const pdfs = saved.filter(f => f.kind === "pdf").length;
  let note = `Your team can now read ${shown} by name.`;

  if (images) note += ` An agent needs the vision toolset to look at an image;`
                    + ` open its brief to grant it.`;
  if (pdfs) note += ` Reading a PDF needs the pdf skill.`;
  bubble("system", note);


  const box = $("input");
  if (!box.value.trim()) {
    box.value = names.length === 1
      ? `Read ${names[0]} and tell me what is in it.`
      : `Read ${names.slice(0, 4).join(", ")} and tell me what they contain.`;
    box.dispatchEvent(new Event("input"));
    box.focus();
    box.select();
  }
}

function resetFilesNote() {
  $("files-note").textContent = mode === "build"
    ? "held for the team you are about to create — press Create team to hand them over"
    : "the only folder this team can reach";
}


function wireDrops() {
  const pane = $("chat-pane") || $("chat").parentElement;
  if (!pane || pane.dataset.dropWired) return;
  pane.dataset.dropWired = "1";

  let depth = 0;
  pane.addEventListener("dragenter", (e) => {
    if (![...e.dataTransfer.types].includes("Files")) return;
    e.preventDefault(); depth++; pane.classList.add("dropping");
  });
  pane.addEventListener("dragover", (e) => {
    if ([...e.dataTransfer.types].includes("Files")) e.preventDefault();
  });
  pane.addEventListener("dragleave", () => {
    if (--depth <= 0) { depth = 0; pane.classList.remove("dropping"); }
  });
  pane.addEventListener("drop", async (e) => {
    if (![...e.dataTransfer.types].includes("Files")) return;
    e.preventDefault(); depth = 0; pane.classList.remove("dropping");
    const files = await filesFromDrop(e.dataTransfer);
    if (files.length) uploadFiles(files);
  });


  $("input").addEventListener("paste", (e) => {
    const imgs = [...(e.clipboardData?.items || [])]
      .filter(i => i.type.startsWith("image/"))
      .map(i => i.getAsFile())
      .filter(Boolean);
    if (!imgs.length) return;
    e.preventDefault();
    const stamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
    uploadFiles(imgs.map((b, n) => new File(
      [b], `pasted-${stamp}${imgs.length > 1 ? "-" + (n + 1) : ""}`
           + "." + (b.type.split("/")[1] || "png"),
      { type: b.type })));
  });
}


async function filesFromDrop(dt) {
  const items = [...(dt.items || [])];
  const entries = items.map(i => i.webkitGetAsEntry?.()).filter(Boolean);
  if (!entries.length) return [...(dt.files || [])];

  const out = [];
  const walk = async (entry, prefix) => {
    if (out.length >= 200) return;
    if (entry.isFile) {
      const file = await new Promise((res, rej) => entry.file(res, rej));

      Object.defineProperty(file, "webkitRelativePath",
                            { value: prefix + entry.name });
      out.push(file);
      return;
    }
    if (entry.isDirectory) {
      const reader = entry.createReader();

      while (true) {
        const batch = await new Promise((res, rej) =>
          reader.readEntries(res, rej));
        if (!batch.length) break;
        for (const child of batch) await walk(child, prefix + entry.name + "/");
      }
    }
  };
  for (const e of entries) await walk(e, "");
  return out;
}

async function removeFile(name) {
  try {
    await api(`/api/teams/${activeTeam}/workspace/${encodeURIComponent(name)}`,
              { method: "DELETE" });
  } catch (e) {
    $("files-note").textContent = e.message || "could not remove that file";
  }
  await loadFiles();
}
