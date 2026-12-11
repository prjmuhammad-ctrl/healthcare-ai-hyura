/**
 * HYURA Floating Siri-Style Realtime Audit Widget for SIMRS EHOS
 * - Shadow DOM isolated (zero CSS conflict with EHOS Bootstrap/jQuery)
 * - Auto-reads EHOS Triase & Pengkajian Dokter form fields (IGD & Poli)
 * - Background task audit via POST /hyura/jobs + GET /hyura/jobs/{job_id}
 * - Draggable Siri-style floating orb + slide-over clinical feedback panel
 */
(function () {
  if (window.__HYURA_WIDGET_LOADED__) return;
  window.__HYURA_WIDGET_LOADED__ = true;

  // Detect API base from script src or global config
  const scriptEl = document.currentScript;
  const inferredOrigin = (() => {
    try {
      if (scriptEl && scriptEl.src) return new URL(scriptEl.src).origin;
    } catch (_) {}
    return window.location.origin;
  })();

  const CONFIG = Object.assign(
    {
      apiBase: inferredOrigin || "http://localhost:8000",
      bridgeKey: "ehos-pusura-bridge-2026",
      dashboardUrl: "http://localhost:8501",
      logoUrl: `${inferredOrigin || "http://localhost:8000"}/widget/hyura-logo.png`,
      debounceMs: 1400,
      defaultEnabled: false,
      defaultUseLlm: false,
      fieldMap: {}, // Optional exact CSS selectors for EHOS CodeIgniter 2 fields
    },
    window.HYURA_CONFIG || {}
  );
  CONFIG.fieldMap = Object.assign({}, CONFIG.fieldMap || {});
  if (!CONFIG.logoUrl) {
    CONFIG.logoUrl = `${CONFIG.apiBase}/widget/hyura-logo.png`;
  }

  // ── State ───────────────────────────────────────────────────
  const state = {
    enabled: localStorage.getItem("hyura_enabled") === "true" || CONFIG.defaultEnabled,
    useLlm: localStorage.getItem("hyura_use_llm") === "true" || CONFIG.defaultUseLlm,
    panelOpen: false,
    inspectorOpen: false,
    status: "idle", // idle | auditing | completed | error
    lastPayloadHash: "",
    lastResult: null,
    lastError: "",
    debounceTimer: null,
    activeJobId: null,
  };

  // ── Smart EHOS DOM Field Reader (CI2 + iframe + AJAX Ready) ──
  function cleanText(s) {
    return (s || "").replace(/\s+/g, " ").trim();
  }

  function getSearchDocuments(rootDoc = document, out = [], depth = 0) {
    if (!rootDoc || depth > 3) return out;
    out.push(rootDoc);
    try {
      const frames = rootDoc.querySelectorAll("iframe, frame");
      for (const fr of frames) {
        try {
          const fdoc = fr.contentDocument || (fr.contentWindow && fr.contentWindow.document);
          if (fdoc && !out.includes(fdoc)) {
            getSearchDocuments(fdoc, out, depth + 1);
          }
        } catch (_) {
          // Cross-origin frame — skip safely
        }
      }
    } catch (_) {}
    return out;
  }

  function isUsableControl(el) {
    if (!el) return false;
    if (el.isContentEditable) return true;
    const tag = el.tagName;
    if (tag === "TEXTAREA" || tag === "SELECT") return true;
    if (tag === "INPUT") {
      const t = (el.type || "text").toLowerCase();
      return !["hidden", "submit", "button", "reset", "image", "file", "checkbox", "radio"].includes(t);
    }
    return false;
  }

  function readElementValue(el) {
    if (!el) return "";
    if (el.isContentEditable) {
      return cleanText(el.innerText || el.textContent || "");
    }
    if (el.tagName === "SELECT") {
      const opt = el.options[el.selectedIndex];
      return cleanText((opt && opt.text) || el.value);
    }
    if (["INPUT", "TEXTAREA"].includes(el.tagName)) {
      return cleanText(el.value);
    }
    return cleanText(el.innerText || el.textContent || "");
  }

  function queryFirstControl(container, excludeEl = null) {
    if (!container) return null;
    if (container !== excludeEl && isUsableControl(container)) return container;
    const controls = container.querySelectorAll("input, textarea, select, [contenteditable='true']");
    for (const c of controls) {
      if (c !== excludeEl && isUsableControl(c)) return c;
    }
    return null;
  }

  function findInputByLabel(patterns, fieldKey = null) {
    const docs = getSearchDocuments();

    // 0. Exact CSS selector override from CONFIG.fieldMap (for EHOS CodeIgniter 2 calibration)
    if (fieldKey && CONFIG.fieldMap && CONFIG.fieldMap[fieldKey]) {
      const customSel = CONFIG.fieldMap[fieldKey];
      for (const doc of docs) {
        try {
          const hit = doc.querySelector(customSel);
          if (hit) return hit;
        } catch (_) {}
      }
    }

    // 1. Direct data-hyura attribute (used in demo or integrated EHOS)
    for (const doc of docs) {
      for (const p of patterns) {
        const direct = doc.querySelector(`[data-hyura="${p}"]`);
        if (direct) return direct;
      }
    }

    // 2. Match by label text -> sibling/next control (Bootstrap/CI2 horizontal & table form layout)
    for (const doc of docs) {
      const labelCandidates = doc.querySelectorAll("label, td, th, span, div.control-label, div.col-form-label");
      for (const el of labelCandidates) {
        if (el.children.length > 2) continue;
        const txt = cleanText(el.textContent).replace(/[\*\:]/g, "").toLowerCase();
        if (!txt || txt.length > 52) continue;
        const matched = patterns.some((p) => {
          const pl = p.toLowerCase();
          return txt === pl || (pl.length >= 4 && txt.includes(pl));
        });
        if (!matched) continue;

        // label[for]
        if (el.tagName === "LABEL" && el.getAttribute("for")) {
          const target = doc.getElementById(el.getAttribute("for"));
          if (target && isUsableControl(target)) return target;
        }
        // Next sibling element(s) (common in CI2 <td>Label</td><td><input></td> or Bootstrap cols)
        let next = el.nextElementSibling;
        for (let i = 0; i < 3 && next; i++, next = next.nextElementSibling) {
          const hit = queryFirstControl(next, el);
          if (hit) return hit;
        }
        // Inside same parent container
        if (el.parentElement) {
          const inner = queryFirstControl(el.parentElement, el);
          if (inner) return inner;
        }
      }
    }

    // 3. Fallback by name/id/placeholder across document + iframes
    for (const doc of docs) {
      const inputs = doc.querySelectorAll("input, textarea, select, [contenteditable='true']");
      for (const inp of inputs) {
        if (!isUsableControl(inp)) continue;
        const attr = `${inp.name || ""} ${inp.id || ""} ${inp.placeholder || ""}`.toLowerCase();
        if (patterns.some((p) => p.length >= 3 && attr.includes(p.toLowerCase()))) {
          return inp;
        }
      }
    }
    return null;
  }

  function readStaticTextByLabel(patterns) {
    // Fallback for CI2 patient header tables where Nama / No.RM / Tgl Lahir are plain <td> text
    const docs = getSearchDocuments();
    for (const doc of docs) {
      const cells = doc.querySelectorAll("td, th, label, span");
      for (const el of cells) {
        if (el.children.length > 1) continue;
        const txt = cleanText(el.textContent).replace(/[\*\:]/g, "").toLowerCase();
        if (!txt || txt.length > 40) continue;
        const matched = patterns.some((p) => {
          const pl = p.toLowerCase();
          return txt === pl || (pl.length >= 4 && txt.includes(pl));
        });
        if (!matched) continue;
        let next = el.nextElementSibling;
        for (let i = 0; i < 2 && next; i++, next = next.nextElementSibling) {
          const val = cleanText(next.textContent).replace(/^:\s*/, "");
          if (val && val !== ":" && val.length <= 120) return val;
        }
      }
    }
    return "";
  }

  function readVal(patterns, fieldKey = null, allowStaticFallback = false) {
    const el = findInputByLabel(patterns, fieldKey);
    if (el) return readElementValue(el);
    if (allowStaticFallback) return readStaticTextByLabel(patterns);
    return "";
  }

  function readNum(patterns, isFloat = false, fieldKey = null) {
    const raw = readVal(patterns, fieldKey).replace(",", ".");
    if (raw === "") return null;
    const m = raw.match(/-?\d+(\.\d+)?/);
    if (!m) return null;
    const n = isFloat ? parseFloat(m[0]) : parseInt(m[0], 10);
    return Number.isNaN(n) ? null : n;
  }

  function readGcsComponent(patterns, fieldKey, maxVal) {
    const n = readNum(patterns, false, fieldKey);
    if (n === null || n < 0 || n > maxVal) return null;
    return n;
  }

  function extractEhosFormData() {
    const namaRaw = readVal(["nama_pasien", "nama pasien", "nama"], "nama_pasien", true);
    const noRm = readVal(["no_rm", "no.rm", "no rm", "rekam medis", "norm"], "no_rm", true);
    const tglLahirRaw = readVal(["tgl_lahir", "tgl lahir", "tanggal lahir"], "tgl_lahir", true);
    const unitRaw = readVal(["unit_pelayanan", "unit pelayanan", "poliklinik", "poli", "ruangan", "unit"], "unit_pelayanan", true);
    const dokumenRaw = readVal(["dokumen_ehos", "nama dokumen", "dokumen"], "dokumen_ehos", true);
    const anamnesis = readVal(
      ["anamnesis", "keluhan_utama", "keluhan utama", "keluhan", "subjektif", "subjective"],
      "anamnesis"
    );
    const riwayat = readVal(["riwayat_singkat", "riwayat penyakit", "riwayat dahulu", "riwayat"], "riwayat_singkat");

    // Parse gender from "(L)" or "(P)" in EHOS Nama field
    let jk = null;
    if (/\(L\)/i.test(namaRaw)) jk = "Laki-laki";
    else if (/\(P\)/i.test(namaRaw)) jk = "Perempuan";

    // Parse age from explicit usia input, "41 Thn 1 Bln 23 Hr", infant "8 Bln", or DD-MM-YYYY DOB
    let usia = readNum(["usia_tahun", "umur", "usia"], false, "usia_tahun");
    if (usia === null) {
      const ageMatch = tglLahirRaw.match(/(\d{1,3})\s*(?:thn|tahun)/i);
      if (ageMatch) {
        usia = parseInt(ageMatch[1], 10);
      } else if (/\b\d{1,2}\s*(?:bln|bulan|hr|hari)\b/i.test(tglLahirRaw)) {
        usia = 0;
      } else {
        const dobMatch = tglLahirRaw.match(/\b(\d{1,2})[-/](\d{1,2})[-/](\d{4})\b/);
        const isoMatch = tglLahirRaw.match(/\b(\d{4})[-/](\d{1,2})[-/](\d{1,2})\b/);
        const now = new Date();
        let y = null, m = null, d = null;
        if (dobMatch) {
          d = parseInt(dobMatch[1], 10);
          m = parseInt(dobMatch[2], 10) - 1;
          y = parseInt(dobMatch[3], 10);
        } else if (isoMatch) {
          y = parseInt(isoMatch[1], 10);
          m = parseInt(isoMatch[2], 10) - 1;
          d = parseInt(isoMatch[3], 10);
        }
        if (y !== null) {
          let calc = now.getFullYear() - y;
          if (now.getMonth() < m || (now.getMonth() === m && now.getDate() < d)) calc -= 1;
          if (calc >= 0 && calc <= 130) usia = calc;
        }
      }
    }

    // Detect unit_layanan: igd vs poli
    const unitLower = `${unitRaw} ${dokumenRaw}`.toLowerCase();
    const isIgd =
      unitLower.includes("gawat darurat") ||
      unitLower.includes("igd") ||
      unitLower.includes("ugd") ||
      unitLower.includes("triase");
    const unitLayanan = isIgd ? "igd" : "poli";

    // Visit ID from EHOS URL (/document_list/<visit_id>/<patient_id>)
    let noKunjungan = readVal(["no_kunjungan_ehos", "no kunjungan", "no_reg", "no registrasi"], "no_kunjungan_ehos", true);
    if (!noKunjungan) {
      const urlMatch = window.location.pathname.match(/document_list\/(\d+)/);
      if (urlMatch) noKunjungan = `EHOS-${urlMatch[1]}`;
    }

    // Logged-in EHOS user (top-right dropdown)
    let ehosUser = null;
    for (const doc of getSearchDocuments()) {
      const userCandidates = doc.querySelectorAll(".navbar .dropdown-toggle, .user-menu, [data-hyura-user]");
      for (const u of userCandidates) {
        const t = cleanText(u.textContent);
        if (t && t.length < 40) {
          ehosUser = t;
          break;
        }
      }
      if (ehosUser) break;
    }

    // Blood pressure: support separate Sistolik/Diastolik OR combined CI2 input ("120/80")
    let tdSistolik = readNum(["td_sistolik", "td - sistolik", "sistolik", "sistole"], false, "td_sistolik");
    let tdDiastolik = readNum(["td_diastolik", "td - diastolik", "diastolik", "diastole"], false, "td_diastolik");
    if (tdSistolik === null || tdDiastolik === null) {
      const tdCombined = readVal(["td_gabungan", "tekanan darah", "tensi", "td"], "td_gabungan");
      const bpMatch = tdCombined.match(/(\d{2,3})\s*\/\s*(\d{2,3})/);
      if (bpMatch) {
        if (tdSistolik === null) tdSistolik = parseInt(bpMatch[1], 10);
        if (tdDiastolik === null) tdDiastolik = parseInt(bpMatch[2], 10);
      }
    }

    const gcsE = readGcsComponent(["gcs_e", "gcs - e", "gcs — e", "e"], "gcs_e", 4);
    const gcsV = readGcsComponent(["gcs_v", "gcs - v", "v"], "gcs_v", 5);
    const gcsM = readGcsComponent(["gcs_m", "gcs - m", "m"], "gcs_m", 6);
    const gcsTotal =
      gcsE !== null || gcsV !== null || gcsM !== null
        ? (gcsE || 0) + (gcsV || 0) + (gcsM || 0)
        : readNum(["gcs"], false, "gcs") ?? 15;

    return {
      unit_layanan: unitLayanan,
      poli_tujuan: unitRaw || (isIgd ? "UNIT GAWAT DARURAT" : "POLI RAWAT JALAN"),
      no_rekam_medis: noRm || null,
      no_kunjungan_ehos: noKunjungan || null,
      nama_pasien: namaRaw || null,
      usia_tahun: usia,
      jenis_kelamin: jk,
      keluhan_utama: anamnesis,
      riwayat_singkat: riwayat || null,
      dokumen_ehos: dokumenRaw || null,
      ehos_user: ehosUser,
      vital_signs: {
        tekanan_darah_sistolik: tdSistolik,
        tekanan_darah_diastolik: tdDiastolik,
        nadi: readNum(["nadi", "heart rate", "denyut nadi", "hr"], false, "nadi"),
        respirasi: readNum(["respirasi", "pernafasan", "pernapasan", "frekuensi napas", "rr"], false, "respirasi"),
        suhu: readNum(["suhu", "temperatur", "temp"], true, "suhu"),
        saturasi_o2: readNum(
          ["saturasi_o2", "spo2", "sp02", "sp o2", "sp 02", "saturasi oksigen", "saturasi", "o2"],
          true,
          "saturasi_o2"
        ),
        gcs: gcsTotal,
        gcs_e: gcsE,
        gcs_v: gcsV,
        gcs_m: gcsM,
        bb_kg: readNum(["bb_kg", "berat badan", "bb"], true, "bb_kg"),
        tb_cm: readNum(["tb_cm", "tinggi badan", "tb"], true, "tb_cm"),
      },
      use_llm: state.useLlm,
    };
  }

  function scanPageFieldsForCalibration() {
    // Structural scan ONLY (no patient values!) to easily calibrate fieldMap in config.js for EHOS CI2
    const docs = getSearchDocuments();
    const lines = [
      `URL: ${window.location.href}`,
      `Accessible Documents (Main + Same-Origin Iframes): ${docs.length}`,
      "",
      "DETECTED FORM CONTROLS (tag | id | name | placeholder | nearby-label | frame):",
    ];
    docs.forEach((doc, docIdx) => {
      const frameTag = docIdx === 0 ? "main" : `iframe#${docIdx}`;
      const controls = doc.querySelectorAll("input, textarea, select, [contenteditable='true']");
      for (const el of controls) {
        if (!isUsableControl(el)) continue;
        let lbl = "";
        if (el.id) {
          const l = doc.querySelector(`label[for="${CSS.escape(el.id)}"]`);
          if (l) lbl = cleanText(l.textContent);
        }
        if (!lbl && el.parentElement && el.parentElement.previousElementSibling) {
          lbl = cleanText(el.parentElement.previousElementSibling.textContent).slice(0, 36);
        }
        const tag = el.isContentEditable ? "CONTENTEDITABLE" : el.tagName;
        lines.push(
          `- ${tag} | id="${el.id || ""}" | name="${el.name || ""}" | ph="${(el.placeholder || "").slice(0, 28)}" | label="${lbl}" | ${frameTag}`
        );
      }
    });
    return lines.join("\n");
  }

  // ── Background Task API Runner ──────────────────────────────
  async function runBackgroundAudit(force = false) {
    const payload = extractEhosFormData();
    if (!payload.keluhan_utama || payload.keluhan_utama.length < 3) {
      if (force) {
        state.status = "error";
        state.lastError = "Isi field Anamnesis / Keluhan terlebih dahulu (minimal 3 karakter).";
        render();
      }
      return;
    }

    const hash = JSON.stringify(payload);
    if (!force && hash === state.lastPayloadHash && state.status === "completed") {
      return;
    }

    state.lastPayloadHash = hash;
    state.status = "auditing";
    state.lastError = "";
    render();

    try {
      const startRes = await fetch(`${CONFIG.apiBase}/hyura/jobs`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-EHOS-Key": CONFIG.bridgeKey,
        },
        body: JSON.stringify(payload),
      });

      if (!startRes.ok) {
        throw new Error(`HTTP ${startRes.status}: ${(await startRes.text()).slice(0, 140)}`);
      }

      const job = await startRes.json();
      const jobId = job.job_id;
      state.activeJobId = jobId;

      // Poll background job until completed or failed
      for (let attempt = 0; attempt < 90; attempt++) {
        if (state.activeJobId !== jobId) return; // Superseded by newer audit
        await new Promise((r) => setTimeout(r, attempt < 5 ? 350 : 800));

        const pollRes = await fetch(`${CONFIG.apiBase}/hyura/jobs/${jobId}`, {
          headers: { "X-EHOS-Key": CONFIG.bridgeKey },
        });
        if (!pollRes.ok) continue;
        const jobData = await pollRes.json();

        if (jobData.status === "completed" && jobData.result) {
          if (state.activeJobId !== jobId) return;
          state.status = "completed";
          state.lastResult = jobData.result;
          render();
          showToast(jobData.result);
          return;
        }
        if (jobData.status === "failed") {
          throw new Error(jobData.error || "Audit background gagal");
        }
      }
      throw new Error("Timeout menunggu background task Hyura.");
    } catch (err) {
      state.status = "error";
      state.lastError = err.message || "Gagal terhubung ke server Hyura.";
      render();
    }
  }

  function scheduleBackgroundAudit() {
    if (!state.enabled) return;
    clearTimeout(state.debounceTimer);
    state.debounceTimer = setTimeout(() => runBackgroundAudit(false), CONFIG.debounceMs);
  }

  // ── Inline Toggle inside EHOS Triage Form Header (if present) ─
  function injectInlineEhosToggle() {
    const anchor = document.querySelector("[data-hyura-toggle-slot]");
    if (!anchor || anchor.dataset.hyuraMounted) return;
    anchor.dataset.hyuraMounted = "1";

    const wrap = document.createElement("div");
    wrap.style.cssText =
      "display:inline-flex;align-items:center;gap:10px;background:rgba(255,255,255,0.16);" +
      "padding:5px 12px;border-radius:999px;font-size:13px;color:#fff;font-family:system-ui,sans-serif;";
    wrap.innerHTML = `
      <img src="${CONFIG.logoUrl}" alt="Hyura" style="width:24px;height:24px;border-radius:50%;object-fit:cover;border:1.5px solid #fff;background:#fff" />
      <span style="font-weight:700">Audit AI Hyura</span>
      <label style="position:relative;display:inline-flex;align-items:center;cursor:pointer;margin:0;gap:6px">
        <input id="hyura-inline-switch" type="checkbox" ${state.enabled ? "checked" : ""}
               style="width:16px;height:16px;accent-color:#38bdf8;cursor:pointer" />
        <span id="hyura-inline-label" style="font-weight:700;font-size:12px">${state.enabled ? "AKTIF (Background)" : "NONAKTIF"}</span>
      </label>
    `;
    anchor.appendChild(wrap);

    const sw = wrap.querySelector("#hyura-inline-switch");
    sw.addEventListener("change", () => setHyuraEnabled(sw.checked));
  }

  function syncInlineToggle() {
    const sw = document.querySelector("#hyura-inline-switch");
    const lbl = document.querySelector("#hyura-inline-label");
    if (sw) sw.checked = state.enabled;
    if (lbl) lbl.textContent = state.enabled ? "AKTIF (Background)" : "NONAKTIF";
  }

  function setHyuraEnabled(val) {
    state.enabled = !!val;
    localStorage.setItem("hyura_enabled", String(state.enabled));
    syncInlineToggle();
    render();
    if (state.enabled) {
      runBackgroundAudit(true);
    }
  }

  // ── Shadow DOM UI (Floating Siri Orb + Slide-over Feedback) ─
  const host = document.createElement("div");
  host.id = "hyura-siri-root";
  host.style.cssText = "position:fixed;inset:0;pointer-events:none;z-index:2147483000;";
  document.body.appendChild(host);
  const shadow = host.attachShadow({ mode: "open" });

  const style = document.createElement("style");
  style.textContent = `
    * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }

    /* Floating Draggable Siri Orb */
    .orb-wrap {
      position: fixed;
      pointer-events: auto;
      user-select: none;
      touch-action: none;
      z-index: 10;
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 6px;
    }

    .orb-btn {
      position: relative;
      width: 72px;
      height: 72px;
      border-radius: 50%;
      padding: 4px;
      border: 2px solid rgba(255,255,255,0.85);
      cursor: grab;
      display: flex;
      align-items: center;
      justify-content: center;
      background: conic-gradient(from 0deg, #38bdf8, #6366f1, #a855f7, #ec4899, #38bdf8);
      box-shadow: 0 10px 28px rgba(79,70,229,0.45);
      transition: transform 0.18s ease, box-shadow 0.25s ease, filter 0.25s ease;
    }
    .orb-btn:active { cursor: grabbing; transform: scale(0.95); }
    .orb-btn:hover { transform: scale(1.07); }

    .orb-btn.off {
      background: linear-gradient(135deg, #64748b, #334155);
      box-shadow: 0 8px 20px rgba(15,23,42,0.35);
      filter: grayscale(35%);
      opacity: 0.92;
    }

    .orb-btn.auditing {
      animation: siriSpinGlow 1.5s ease-in-out infinite;
      box-shadow: 0 0 0 6px rgba(56,189,248,0.35), 0 0 32px rgba(168,85,247,0.75);
    }

    .orb-btn.triage-merah {
      background: conic-gradient(from 0deg, #ef4444, #f97316, #dc2626, #ef4444);
      box-shadow: 0 0 0 5px rgba(239,68,68,0.3), 0 12px 28px rgba(220,38,38,0.55);
      animation: pulseRed 2s ease-in-out infinite;
    }
    .orb-btn.triage-kuning {
      background: conic-gradient(from 0deg, #fbbf24, #f59e0b, #eab308, #fbbf24);
      box-shadow: 0 0 0 4px rgba(245,158,11,0.28), 0 10px 26px rgba(217,119,6,0.48);
    }
    .orb-btn.triage-hijau {
      background: conic-gradient(from 0deg, #34d399, #10b981, #059669, #34d399);
      box-shadow: 0 0 0 4px rgba(16,185,129,0.28), 0 10px 26px rgba(5,150,105,0.45);
    }

    .orb-core {
      width: 100%;
      height: 100%;
      border-radius: 50%;
      background: #e0f2fe;
      overflow: hidden;
      position: relative;
      display: flex;
      align-items: center;
      justify-content: center;
      border: 2px solid #ffffff;
    }
    .orb-core img {
      width: 100%;
      height: 100%;
      object-fit: cover;
      pointer-events: none;
      display: block;
    }
    .orb-spin-overlay {
      position: absolute;
      inset: 0;
      background: rgba(15, 23, 42, 0.42);
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 20px;
      color: #fff;
    }
    .panel-avatar {
      width: 38px;
      height: 38px;
      border-radius: 50%;
      object-fit: cover;
      border: 2px solid rgba(255,255,255,0.85);
      background: #fff;
      flex-shrink: 0;
    }

    .orb-badge {
      position: absolute;
      top: -4px;
      right: -4px;
      min-width: 24px;
      height: 24px;
      padding: 0 6px;
      border-radius: 999px;
      background: #0f172a;
      color: #fff;
      font-size: 11px;
      font-weight: 800;
      display: flex;
      align-items: center;
      justify-content: center;
      border: 2px solid #fff;
      box-shadow: 0 3px 8px rgba(0,0,0,0.25);
    }

    .orb-pill {
      background: rgba(15, 23, 42, 0.88);
      color: #f8fafc;
      font-size: 10px;
      font-weight: 700;
      padding: 3px 9px;
      border-radius: 999px;
      letter-spacing: 0.3px;
      box-shadow: 0 4px 12px rgba(0,0,0,0.25);
      white-space: nowrap;
    }

    @keyframes siriSpinGlow {
      0% { filter: hue-rotate(0deg); transform: scale(1); }
      50% { filter: hue-rotate(45deg); transform: scale(1.07); }
      100% { filter: hue-rotate(0deg); transform: scale(1); }
    }
    @keyframes pulseRed {
      0%, 100% { box-shadow: 0 0 0 4px rgba(239,68,68,0.32), 0 12px 28px rgba(220,38,38,0.55); }
      50% { box-shadow: 0 0 0 11px rgba(239,68,68,0.12), 0 12px 32px rgba(220,38,38,0.7); }
    }

    /* Toast notification bubble */
    .toast {
      position: fixed;
      pointer-events: auto;
      background: #0f172a;
      color: #f8fafc;
      border-radius: 12px;
      padding: 10px 14px;
      font-size: 12.5px;
      box-shadow: 0 12px 30px rgba(0,0,0,0.32);
      border-left: 4px solid #38bdf8;
      max-width: 310px;
      cursor: pointer;
      animation: fadeSlide 0.25s ease;
    }
    @keyframes fadeSlide {
      from { opacity: 0; transform: translateY(8px); }
      to { opacity: 1; transform: translateY(0); }
    }

    /* Floating Feedback Panel (anchored near Hyura orb, strictly clamped in viewport) */
    .panel {
      position: fixed;
      background: #ffffff;
      border-radius: 16px;
      box-shadow: 0 24px 60px rgba(15,23,42,0.32);
      border: 1px solid #e2e8f0;
      pointer-events: auto;
      display: flex;
      flex-direction: column;
      overflow: hidden;
      z-index: 20;
    }
    .panel-header {
      cursor: grab;
      user-select: none;
      touch-action: none;
      background: linear-gradient(135deg, #0f4c75, #1b6ca8, #4f46e5);
      color: #fff;
      padding: 14px 16px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
    }
    .panel-header:active { cursor: grabbing; }
    .panel-title { font-size: 15px; font-weight: 800; display: flex; align-items: center; gap: 6px; }
    .panel-sub { font-size: 11px; opacity: 0.85; margin-top: 2px; }
    .close-btn {
      background: rgba(255,255,255,0.18);
      border: none;
      color: #fff;
      width: 30px;
      height: 30px;
      border-radius: 8px;
      font-size: 16px;
      cursor: pointer;
    }
    .close-btn:hover { background: rgba(255,255,255,0.3); }

    .controls {
      padding: 10px 14px;
      background: #f8fafc;
      border-bottom: 1px solid #e2e8f0;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      font-size: 12px;
      color: #334155;
    }
    .ctrl-group { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
    .ctrl-label { display: inline-flex; align-items: center; gap: 5px; cursor: pointer; font-weight: 600; }
    .btn-primary {
      background: #1b6ca8;
      color: #fff;
      border: none;
      border-radius: 8px;
      padding: 6px 12px;
      font-size: 12px;
      font-weight: 700;
      cursor: pointer;
    }
    .btn-primary:hover { background: #155a8a; }
    .btn-secondary {
      background: #e2e8f0;
      color: #0f172a;
      border: none;
      border-radius: 8px;
      padding: 6px 10px;
      font-size: 12px;
      font-weight: 600;
      cursor: pointer;
    }

    .panel-body {
      flex: 1;
      overflow-y: auto;
      padding: 14px;
      color: #1e293b;
      font-size: 13px;
    }

    .triage-box {
      border-radius: 10px;
      padding: 10px 12px;
      margin-bottom: 12px;
      border: 1.5px solid #cbd5e1;
    }
    .triage-box.merah { background: #fef2f2; border-color: #ef4444; color: #991b1b; }
    .triage-box.kuning { background: #fffbeb; border-color: #f59e0b; color: #92400e; }
    .triage-box.hijau { background: #f0fdf4; border-color: #22c55e; color: #166534; }

    .metrics {
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 8px;
      margin-bottom: 12px;
    }
    .metric {
      background: #f8fafc;
      border: 1px solid #e2e8f0;
      border-radius: 8px;
      padding: 8px;
      text-align: center;
    }
    .metric .val { font-size: 16px; font-weight: 800; color: #0f4c75; }
    .metric .lbl { font-size: 10.5px; color: #64748b; }

    .section-title {
      font-size: 12.5px;
      font-weight: 800;
      color: #0f172a;
      margin: 12px 0 6px;
      text-transform: uppercase;
      letter-spacing: 0.4px;
    }

    .alert-card {
      padding: 8px 10px;
      border-radius: 8px;
      margin-bottom: 6px;
      font-size: 12px;
      border-left: 3.5px solid #f59e0b;
      background: #fffbeb;
    }
    .alert-card.high { border-left-color: #ef4444; background: #fef2f2; }
    .alert-card.low { border-left-color: #22c55e; background: #f0fdf4; }

    .dx-card {
      border: 1px solid #e2e8f0;
      border-left: 4px solid #1b6ca8;
      border-radius: 10px;
      padding: 10px 12px;
      margin-bottom: 10px;
      background: #ffffff;
      box-shadow: 0 2px 6px rgba(15,23,42,0.04);
    }
    .dx-card.banding { border-left-color: #7c3aed; }
    .dx-head { display: flex; justify-content: space-between; align-items: center; gap: 6px; flex-wrap: wrap; }
    .dx-name { font-weight: 800; font-size: 13.5px; color: #0f172a; }
    .icd { background: #e2e8f0; padding: 1px 6px; border-radius: 4px; font-size: 11px; font-weight: 700; margin-left: 4px; }
    .tag { font-size: 10px; font-weight: 800; padding: 2px 8px; border-radius: 999px; background: #dbeafe; color: #1e40af; }
    .tag.banding { background: #f3e8ff; color: #6b21a8; }

    .dx-list-title { font-size: 11.5px; font-weight: 700; color: #334155; margin: 7px 0 3px; }
    ul.dx-list { margin: 0; padding-left: 16px; font-size: 12px; color: #334155; line-height: 1.45; }
    .src { font-size: 11px; color: #64748b; margin-top: 6px; }
    .disclaimer {
      font-size: 11px;
      color: #475569;
      background: #f1f5f9;
      padding: 8px 10px;
      border-radius: 8px;
      margin-top: 10px;
    }
    .panel-footer {
      padding: 10px 14px;
      border-top: 1px solid #e2e8f0;
      background: #f8fafc;
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 8px;
    }
  `;
  shadow.appendChild(style);

  const container = document.createElement("div");
  shadow.appendChild(container);

  // Saved orb position (bottom-right default)
  const savedPos = (() => {
    try {
      return JSON.parse(localStorage.getItem("hyura_orb_pos") || "null");
    } catch (_) {
      return null;
    }
  })();
  let orbPos = savedPos || { x: Math.max(16, window.innerWidth - 96), y: Math.max(80, window.innerHeight - 130) };

  function clampPos(x, y) {
    return {
      x: Math.min(Math.max(10, x), Math.max(10, window.innerWidth - 82)),
      y: Math.min(Math.max(10, y), Math.max(10, window.innerHeight - 96)),
    };
  }
  orbPos = clampPos(orbPos.x, orbPos.y);

  function computePanelBox(pos) {
    const pad = 12;
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const orbW = 76;
    const orbH = 96;
    const gap = 12;
    const width = Math.min(430, Math.max(280, vw - pad * 2));
    const height = Math.min(620, Math.max(320, vh - pad * 2));

    let left;
    const spaceLeft = pos.x - gap - pad;
    const spaceRight = vw - (pos.x + orbW + gap) - pad;
    if (pos.x + orbW / 2 > vw / 2) {
      left = spaceLeft >= width ? pos.x - width - gap : pos.x - width + orbW;
    } else {
      left = spaceRight >= width ? pos.x + orbW + gap : pos.x;
    }

    let top;
    if (pos.y + orbH / 2 > vh / 2) {
      top = pos.y + orbH - height;
    } else {
      top = pos.y;
    }

    // Strict clamping so panel never overflows any viewport edge
    left = Math.min(Math.max(pad, left), Math.max(pad, vw - width - pad));
    top = Math.min(Math.max(pad, top), Math.max(pad, vh - height - pad));

    return {
      left: Math.round(left),
      top: Math.round(top),
      width: Math.round(width),
      height: Math.round(height),
    };
  }

  let toastEl = null;
  function showToast(result) {
    if (state.panelOpen) return;
    if (toastEl) toastEl.remove();
    const t = document.createElement("div");
    t.className = "toast";
    const triage = (result.triage_level || "hijau").toUpperCase();
    const topDx = (result.rekomendasi_diagnosis && result.rekomendasi_diagnosis[0])
      ? result.rekomendasi_diagnosis[0].nama_diagnosis
      : "Audit TTV selesai";
    const toastW = Math.min(310, window.innerWidth - 24);
    const toastH = 88;
    const tLeft = Math.min(
      Math.max(12, orbPos.x + 36 > window.innerWidth / 2 ? orbPos.x - toastW - 10 : orbPos.x + 84),
      Math.max(12, window.innerWidth - toastW - 12)
    );
    const tTop = Math.min(
      Math.max(12, orbPos.y),
      Math.max(12, window.innerHeight - toastH - 12)
    );
    t.style.left = `${Math.round(tLeft)}px`;
    t.style.top = `${Math.round(tTop)}px`;
    t.style.width = `${Math.round(toastW)}px`;
    t.innerHTML = `
      <div style="display:flex;align-items:center;gap:10px">
        <img src="${escapeHtml(CONFIG.logoUrl)}" alt="Hyura" style="width:36px;height:36px;border-radius:50%;object-fit:cover;border:2px solid #38bdf8;flex-shrink:0;background:#fff" />
        <div>
          <div style="font-weight:800;margin-bottom:2px">Hyura Feedback Siap (${triage})</div>
          <div style="opacity:0.9">Top rekomendasi: <strong>${escapeHtml(topDx)}</strong> · EWS ${result.ews_score}</div>
          <div style="font-size:11px;color:#38bdf8;margin-top:3px">Klik untuk lihat pemeriksaan & terapi →</div>
        </div>
      </div>
    `;
    t.addEventListener("click", () => {
      t.remove();
      state.panelOpen = true;
      render();
    });
    shadow.appendChild(t);
    toastEl = t;
    setTimeout(() => {
      if (t.parentNode) t.remove();
    }, 6500);
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatCopySummary(res) {
    const lines = [
      `[HYURA AUDIT REALTIME - ${(res.unit_layanan || "").toUpperCase()}]`,
      `Triage: ${(res.triage_level || "").toUpperCase()} | EWS: ${res.ews_score} | qSOFA: ${res.qsofa_score}/3`,
      `Ringkasan: ${res.ringkasan_klinis || "-"}`,
    ];
    if (res.rekomendasi_diagnosis && res.rekomendasi_diagnosis.length) {
      lines.push("", "REKOMENDASI BERBASIS PPK/PNPK/CP RS:");
      res.rekomendasi_diagnosis.forEach((dx, idx) => {
        lines.push(`${idx + 1}. ${dx.nama_diagnosis} (${dx.kode_icd10 || "-"}) [${dx.tipe}]`);
        if (dx.pemeriksaan_lanjutan?.length) lines.push(`   - Pemeriksaan: ${dx.pemeriksaan_lanjutan.join("; ")}`);
        if (dx.rekomendasi_terapi?.length) lines.push(`   - Terapi: ${dx.rekomendasi_terapi.join("; ")}`);
      });
    }
    return lines.join("\n");
  }

  function render() {
    orbPos = clampPos(orbPos.x, orbPos.y);
    const res = state.lastResult;
    const triage = res ? (res.triage_level || "hijau") : "";
    let orbClass = "orb-btn";
    let pillText = "Hyura OFF";
    let badgeHtml = "";

    if (!state.enabled) {
      orbClass += " off";
      pillText = "Hyura OFF";
    } else if (state.status === "auditing") {
      orbClass += " auditing";
      pillText = "Mengaudit...";
    } else if (state.status === "completed" && res) {
      orbClass += ` triage-${triage}`;
      pillText = `Hyura · ${triage.toUpperCase()}`;
      const count = (res.vital_alerts?.length || 0) + (res.rekomendasi_diagnosis?.length || 0);
      badgeHtml = `<span class="orb-badge">${count}</span>`;
    } else {
      pillText = "Hyura ON";
    }

    let panelHtml = "";
    if (state.panelOpen) {
      let bodyHtml = "";
      if (state.inspectorOpen) {
        const snap = extractEhosFormData();
        const v = snap.vital_signs || {};
        const docCount = getSearchDocuments().length;
        const rows = [
          ["Nama Pasien", snap.nama_pasien],
          ["No. RM", snap.no_rekam_medis],
          ["Usia (Thn)", snap.usia_tahun !== null ? `${snap.usia_tahun} thn (${snap.usia_tahun < 18 ? "Anak/Remaja" : "Dewasa"})` : null],
          ["Unit / Poli", `${(snap.unit_layanan || "").toUpperCase()} · ${snap.poli_tujuan || "-"}`],
          ["Anamnesis / Keluhan*", snap.keluhan_utama || null],
          ["TD (mmHg)", v.tekanan_darah_sistolik !== null || v.tekanan_darah_diastolik !== null ? `${v.tekanan_darah_sistolik ?? "-"}/${v.tekanan_darah_diastolik ?? "-"}` : null],
          ["Nadi (x/mnt)", v.nadi],
          ["RR (x/mnt)", v.respirasi],
          ["Suhu (°C)", v.suhu],
          ["SpO2 (%)", v.saturasi_o2],
          ["GCS", v.gcs !== null ? `${v.gcs}${v.gcs_e !== null ? ` (E${v.gcs_e}V${v.gcs_v}M${v.gcs_m})` : ""}` : null],
          ["BB / TB", v.bb_kg !== null || v.tb_cm !== null ? `${v.bb_kg ?? "-"} kg / ${v.tb_cm ?? "-"} cm` : null],
        ];
        const rowsHtml = rows
          .map(([label, val]) => {
            const ok = val !== null && val !== undefined && String(val).trim() !== "";
            return `
              <div style="display:flex;justify-content:space-between;gap:8px;padding:6px 8px;border-bottom:1px solid #e2e8f0;font-size:12px">
                <span style="color:#475569;font-weight:600">${ok ? "✅" : "❌"} ${escapeHtml(label)}</span>
                <span style="color:${ok ? "#0f172a" : "#dc2626"};text-align:right;max-width:220px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${escapeHtml(ok ? String(val) : "Belum terbaca")}">
                  ${escapeHtml(ok ? String(val) : "Belum terbaca")}
                </span>
              </div>`;
          })
          .join("");

        bodyHtml = `
          <div class="alert-card low" style="margin-bottom:10px">
            <strong>🔍 Mode Kalibrasi EHOS (CodeIgniter 2)</strong><br/>
            Halaman &amp; iframe terbaca: <strong>${docCount} dokumen</strong> · Server AI: <code>${escapeHtml(CONFIG.apiBase)}</code>
          </div>
          <div style="border:1px solid #e2e8f0;border-radius:10px;overflow:hidden;background:#fff;margin-bottom:10px">
            ${rowsHtml}
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap">
            <button class="btn-primary" id="hyura-inspect-refresh">🔄 Refresh Pembacaan</button>
            <button class="btn-secondary" id="hyura-copy-calib">📋 Salin Struktur Field CI2</button>
          </div>
          <div class="disclaimer">
            💡 Jika ada field bertanda ❌ di EHOS live, klik <strong>Salin Struktur Field CI2</strong> (hanya menyalin <code>id</code>/<code>name</code> input, tanpa data pasien) lalu masukkan selectornya ke <code>fieldMap</code> di <code>ehos_extension/config.js</code>.
          </div>
        `;
      } else if (state.status === "auditing") {
        bodyHtml = `
          <div style="text-align:center;padding:32px 12px">
            <div style="font-size:32px;margin-bottom:8px">⚡</div>
            <div style="font-weight:800;font-size:14px;color:#0f4c75">Hyura sedang mengaudit di background...</div>
            <div style="font-size:12px;color:#64748b;margin-top:4px">Menganalisis TTV & mencocokkan database PPK / PNPK / CP RS</div>
          </div>`;
      } else if (state.status === "error") {
        bodyHtml = `<div class="alert-card high"><strong>⚠️ Perhatian:</strong> ${escapeHtml(state.lastError)}</div>`;
      } else if (!res) {
        bodyHtml = `
          <div style="padding:18px 8px;color:#475569;line-height:1.5">
            <strong>Hyura siap membantu di form Triase / Poli EHOS.</strong><br/>
            Aktifkan <strong>Auto-Audit</strong> agar Hyura otomatis membaca <em>Anamnesis</em> & <em>TTV</em> di background, atau klik <strong>Audit Sekarang</strong>.
          </div>`;
      } else {
        const alertsHtml = (res.vital_alerts || []).length
          ? res.vital_alerts
              .map(
                (a) => `
              <div class="alert-card ${escapeHtml((a.severity || "").toLowerCase())}">
                <strong>${escapeHtml(a.parameter)} (${escapeHtml(a.nilai)})</strong><br/>
                ${escapeHtml(a.pesan)}
              </div>`
              )
              .join("")
          : `<div class="alert-card low">✅ Semua parameter TTV dalam batas relatif stabil.</div>`;

        const dxHtml = (res.rekomendasi_diagnosis || []).length
          ? res.rekomendasi_diagnosis
              .map((dx, i) => {
                const isBanding = dx.tipe !== "diagnosis_kerja";
                return `
                  <div class="dx-card ${isBanding ? "banding" : ""}">
                    <div class="dx-head">
                      <span class="dx-name">${i + 1}. ${escapeHtml(dx.nama_diagnosis)}<span class="icd">${escapeHtml(dx.kode_icd10 || "-")}</span></span>
                      <span class="tag ${isBanding ? "banding" : ""}">${isBanding ? "DIAGNOSIS BANDING" : "DIAGNOSIS KERJA"}</span>
                    </div>
                    <div style="font-size:12px;color:#475569;margin-top:4px">${escapeHtml(dx.alasan_klinis)}</div>
                    <div class="dx-list-title">🔬 Pemeriksaan Lanjutan</div>
                    <ul class="dx-list">${(dx.pemeriksaan_lanjutan || []).map((x) => `<li>${escapeHtml(x)}</li>`).join("")}</ul>
                    <div class="dx-list-title">💊 Rekomendasi Terapi</div>
                    <ul class="dx-list">${(dx.rekomendasi_terapi || []).map((x) => `<li>${escapeHtml(x)}</li>`).join("")}</ul>
                    <div class="dx-list-title">📋 Checklist Klaim BPJS</div>
                    <ul class="dx-list">${(dx.checklist_klaim_bpjs || []).map((x) => `<li>${escapeHtml(x)}</li>`).join("")}</ul>
                    <div class="src">📖 ${escapeHtml((dx.sumber_panduan || []).join(", "))}</div>
                  </div>`;
              })
              .join("")
          : `<div class="alert-card">Belum ada PPK/PNPK/CP cocok di database. Upload PPK RS atau klik Load Sample di Dashboard.</div>`;

        const ageGroupTag = res.kelompok_usia === "anak"
          ? `<span style="background:#f3e8ff;color:#6b21a8;padding:2px 7px;border-radius:999px;font-size:10.5px;font-weight:700;margin-left:6px">🧒 Anak/Remaja${res.usia_tahun !== null && res.usia_tahun !== undefined ? ` (${res.usia_tahun} thn)` : ""}</span>`
          : (res.kelompok_usia === "dewasa"
              ? `<span style="background:#dbeafe;color:#1e40af;padding:2px 7px;border-radius:999px;font-size:10.5px;font-weight:700;margin-left:6px">🧑 Dewasa${res.usia_tahun !== null && res.usia_tahun !== undefined ? ` (${res.usia_tahun} thn)` : ""}</span>`
              : "");

        bodyHtml = `
          <div class="triage-box ${escapeHtml(triage)}">
            <div style="font-weight:800;font-size:13px;display:flex;align-items:center;flex-wrap:wrap;gap:4px">
              <span>TRIAGE ${escapeHtml(triage.toUpperCase())} · ${escapeHtml((res.unit_layanan || "").toUpperCase())} (${res.duration_seconds}s)</span>
              ${ageGroupTag}
            </div>
            <div style="font-size:12px;margin-top:4px">${escapeHtml(res.ringkasan_klinis)}</div>
          </div>
          <div class="metrics">
            <div class="metric"><div class="val">${res.ews_score}</div><div class="lbl">Skor EWS</div></div>
            <div class="metric"><div class="val">${res.qsofa_score}/3</div><div class="lbl">Skor qSOFA</div></div>
            <div class="metric"><div class="val">${(res.rekomendasi_diagnosis || []).length}</div><div class="lbl">Opsi Diagnosis</div></div>
          </div>
          <div class="section-title">🚨 Audit Tanda-Tanda Vital</div>
          ${alertsHtml}
          <div class="section-title">🩺 Rekomendasi PPK / PNPK / CP</div>
          ${dxHtml}
          <div class="disclaimer">ℹ️ ${escapeHtml(res.disclaimer)}</div>
        `;
      }

      const pBox = computePanelBox(orbPos);
      panelHtml = `
        <div class="panel" id="hyura-panel" style="left:${pBox.left}px;top:${pBox.top}px;width:${pBox.width}px;height:${pBox.height}px">
          <div class="panel-header" id="hyura-panel-header" title="Geser untuk memindahkan panel & logo Hyura">
            <div style="display:flex;align-items:center;gap:10px">
              <img class="panel-avatar" src="${escapeHtml(CONFIG.logoUrl)}" alt="Hyura" />
              <div>
                <div class="panel-title">HYURA AI · EHOS Assistant</div>
                <div class="panel-sub">RS Pusura Candi · Audit Triase Berbasis PPK/PNPK/CP</div>
              </div>
            </div>
            <button class="close-btn" id="hyura-close" title="Tutup">✕</button>
          </div>
          <div class="controls">
            <div class="ctrl-group">
              <label class="ctrl-label">
                <input type="checkbox" id="hyura-enable-chk" ${state.enabled ? "checked" : ""}/>
                Auto-Audit
              </label>
              <label class="ctrl-label" title="Centang untuk sintesis AI Ollama (lebih lambat di CPU)">
                <input type="checkbox" id="hyura-llm-chk" ${state.useLlm ? "checked" : ""}/>
                AI Ollama
              </label>
            </div>
            <div style="display:flex;gap:6px;align-items:center">
              <button class="btn-secondary" id="hyura-toggle-inspect" title="Cek field EHOS yang terbaca Hyura">
                ${state.inspectorOpen ? "⬅️ Hasil Audit" : "🔍 Cek Data"}
              </button>
              <button class="btn-primary" id="hyura-run-now">⚡ Audit Sekarang</button>
            </div>
          </div>
          <div class="panel-body">${bodyHtml}</div>
          <div class="panel-footer">
            <button class="btn-secondary" id="hyura-copy" ${res ? "" : "disabled"}>📋 Salin Hasil</button>
            <a href="${escapeHtml(CONFIG.dashboardUrl)}" target="_blank" style="font-size:12px;color:#1b6ca8;font-weight:700;text-decoration:none">
              Dashboard Case Manager ↗
            </a>
          </div>
        </div>
      `;
    }

    container.innerHTML = `
      <div class="orb-wrap" id="hyura-orb-wrap" style="left:${orbPos.x}px;top:${orbPos.y}px">
        <div class="${orbClass}" id="hyura-orb-btn" title="Hyura AI — Geser atau Klik">
          <div class="orb-core">
            <img src="${escapeHtml(CONFIG.logoUrl)}" alt="Hyura" draggable="false" />
            ${state.status === "auditing" ? '<div class="orb-spin-overlay">⏳</div>' : ""}
          </div>
          ${badgeHtml}
        </div>
        <div class="orb-pill">${pillText}</div>
      </div>
      ${panelHtml}
    `;

    bindEvents();
  }

  // Single global drag state (prevents duplicate window listeners across re-renders)
  let dragState = null;
  function applyDragMove(clientX, clientY) {
    if (!dragState) return;
    const dx = clientX - dragState.startX;
    const dy = clientY - dragState.startY;
    if (Math.abs(dx) > 6 || Math.abs(dy) > 6) dragState.moved = true;
    orbPos = clampPos(dragState.origX + dx, dragState.origY + dy);
    if (dragState.orbWrap) {
      dragState.orbWrap.style.left = `${orbPos.x}px`;
      dragState.orbWrap.style.top = `${orbPos.y}px`;
    }
    const panelEl = dragState.panelEl || shadow.getElementById("hyura-panel");
    if (panelEl) {
      const box = computePanelBox(orbPos);
      panelEl.style.left = `${box.left}px`;
      panelEl.style.top = `${box.top}px`;
      panelEl.style.width = `${box.width}px`;
      panelEl.style.height = `${box.height}px`;
    }
  }
  window.addEventListener("mousemove", (e) => applyDragMove(e.clientX, e.clientY));
  window.addEventListener("touchmove", (e) => {
    if (!dragState || !e.touches[0]) return;
    applyDragMove(e.touches[0].clientX, e.touches[0].clientY);
  }, { passive: true });
  const finishDrag = () => {
    if (!dragState) return;
    const wasMoved = dragState.moved;
    const source = dragState.source;
    dragState = null;
    if (wasMoved) {
      localStorage.setItem("hyura_orb_pos", JSON.stringify(orbPos));
    } else if (source === "orb") {
      state.panelOpen = !state.panelOpen;
      render();
    }
  };
  window.addEventListener("mouseup", finishDrag);
  window.addEventListener("touchend", finishDrag);

  function bindEvents() {
    const orbWrap = shadow.getElementById("hyura-orb-wrap");
    const orbBtn = shadow.getElementById("hyura-orb-btn");
    const panelEl = shadow.getElementById("hyura-panel");
    const panelHeader = shadow.getElementById("hyura-panel-header");

    if (orbBtn && orbWrap) {
      const onDown = (e) => {
        const pt = e.touches ? e.touches[0] : e;
        dragState = {
          source: "orb",
          orbWrap,
          panelEl,
          moved: false,
          startX: pt.clientX,
          startY: pt.clientY,
          origX: orbPos.x,
          origY: orbPos.y,
        };
      };
      orbBtn.addEventListener("mousedown", onDown);
      orbBtn.addEventListener("touchstart", onDown, { passive: true });
    }

    if (panelHeader && orbWrap) {
      const onPanelDown = (e) => {
        if (e.target && e.target.closest && e.target.closest("#hyura-close")) return;
        const pt = e.touches ? e.touches[0] : e;
        dragState = {
          source: "panel",
          orbWrap,
          panelEl,
          moved: false,
          startX: pt.clientX,
          startY: pt.clientY,
          origX: orbPos.x,
          origY: orbPos.y,
        };
      };
      panelHeader.addEventListener("mousedown", onPanelDown);
      panelHeader.addEventListener("touchstart", onPanelDown, { passive: true });
    }

    const closeBtn = shadow.getElementById("hyura-close");
    if (closeBtn) closeBtn.addEventListener("click", () => { state.panelOpen = false; render(); });

    const enChk = shadow.getElementById("hyura-enable-chk");
    if (enChk) enChk.addEventListener("change", () => setHyuraEnabled(enChk.checked));

    const llmChk = shadow.getElementById("hyura-llm-chk");
    if (llmChk) {
      llmChk.addEventListener("change", () => {
        state.useLlm = llmChk.checked;
        localStorage.setItem("hyura_use_llm", String(state.useLlm));
      });
    }

    const runBtn = shadow.getElementById("hyura-run-now");
    if (runBtn) {
      runBtn.addEventListener("click", () => {
        state.inspectorOpen = false;
        if (!state.enabled) {
          state.enabled = true;
          localStorage.setItem("hyura_enabled", "true");
          syncInlineToggle();
        }
        runBackgroundAudit(true);
      });
    }

    const inspectToggle = shadow.getElementById("hyura-toggle-inspect");
    if (inspectToggle) {
      inspectToggle.addEventListener("click", () => {
        state.inspectorOpen = !state.inspectorOpen;
        render();
      });
    }

    const inspectRefresh = shadow.getElementById("hyura-inspect-refresh");
    if (inspectRefresh) {
      inspectRefresh.addEventListener("click", () => render());
    }

    const copyCalibBtn = shadow.getElementById("hyura-copy-calib");
    if (copyCalibBtn) {
      copyCalibBtn.addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText(scanPageFieldsForCalibration());
          copyCalibBtn.textContent = "✅ Struktur Field Tersalin!";
          setTimeout(() => { copyCalibBtn.textContent = "📋 Salin Struktur Field CI2"; }, 2200);
        } catch (_) {}
      });
    }

    const copyBtn = shadow.getElementById("hyura-copy");
    if (copyBtn && state.lastResult) {
      copyBtn.addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText(formatCopySummary(state.lastResult));
          copyBtn.textContent = "✅ Tersalin!";
          setTimeout(() => { copyBtn.textContent = "📋 Salin Hasil"; }, 1800);
        } catch (_) {}
      });
    }
  }

  // Listen to EHOS form changes across main document + same-origin iframes (CI2 AJAX ready)
  const boundDocs = new WeakSet();
  function bindDocFormListeners(doc) {
    if (!doc || boundDocs.has(doc)) return;
    boundDocs.add(doc);
    const onFieldEdit = (e) => {
      if (e.target && isUsableControl(e.target)) {
        scheduleBackgroundAudit();
      }
    };
    doc.addEventListener("input", onFieldEdit, true);
    doc.addEventListener("change", onFieldEdit, true);
  }

  function attachAllFrameListeners() {
    for (const doc of getSearchDocuments()) {
      bindDocFormListeners(doc);
      try {
        doc.querySelectorAll("iframe, frame").forEach((fr) => {
          if (!fr.dataset.hyuraBound) {
            fr.dataset.hyuraBound = "1";
            fr.addEventListener("load", () => attachAllFrameListeners());
          }
        });
      } catch (_) {}
    }
  }
  attachAllFrameListeners();

  // Watch for dynamically injected CI2 AJAX forms / iframes
  try {
    const mo = new MutationObserver(() => attachAllFrameListeners());
    mo.observe(document.body, { childList: true, subtree: true });
  } catch (_) {}

  window.addEventListener("resize", () => render());

  // Initialize
  injectInlineEhosToggle();
  render();
  if (state.enabled) {
    setTimeout(() => runBackgroundAudit(false), 700);
  }
})();
