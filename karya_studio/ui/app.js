/* Karya's Studio — Visible Auto-Editor Choreography Frontend Engine
 * Features:
 *   1. Virtual Ghost Cursor / Auto-Pointer gliding to Media Pool, Timeline, and Inspector Sliders
 *   2. Smooth FLIP (First-Last-Invert-Play) clip slide/swap animations on Timeline V1
 *   3. Live Playhead scrubbing + real-time 60fps Program Monitor preview (Zoom, Color, Halation, Titles, J-Cut meters)
 *   4. Floating contextual status micro-labels above the timeline & playhead
 *   5. Pause / Resume / Step-by-Step / Speed / Manual Override / Undo / Gate 1 Resolve XML+OTIO Export
 */

const PX_PER_SEC = 58;
const TRACK_LABEL_WIDTH = 108; // 100px label + 8px lane padding

let MEDIA_POOL = [];
let TIMELINE = {
  name: "Karya_Visible_Edit",
  fps: 24,
  v1: [],
  v3_titles: [],
  markers: [],
};
let UNDO_STACK = [];
let SELECTED_CLIP_ID = null;

// Playback & Choreography State
let PLAYHEAD_SEC = 0.0;
let MONITOR_PLAYING = false;
let LAST_RAF_TS = 0;

let CHOREO_SPEED = 1.0; // 0 = Instant, 0.6, 1, 2
let CHOREO_QUEUE = [];
let CHOREO_CURSOR = 0;
let CHOREO_RUNNING = false;
let CHOREO_PAUSED = false;
let CHOREO_RUN_ID = 0;
let LAST_EXPORT_XML = "";
let LAST_EXPORT_NAME = "Karya_Edit.xml";

// ─── SAFE HTML ESCAPING ─────────────────────────────────────────────────────
function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function fmtTC(sec, fps = 24) {
  const s = Math.max(0, Number(sec) || 0);
  const totalFrames = Math.floor(s * fps);
  const ff = totalFrames % fps;
  const totalSec = Math.floor(totalFrames / fps);
  const ss = totalSec % 60;
  const mm = Math.floor(totalSec / 60) % 60;
  const hh = 1 + Math.floor(totalSec / 3600);
  return `${String(hh).padStart(2, "0")}:${String(mm).padStart(2, "0")}:${String(ss).padStart(2, "0")}:${String(ff).padStart(2, "0")}`;
}

function waitMs(ms) {
  if (CHOREO_SPEED === 0 || ms <= 0) return Promise.resolve();
  const scaled = Math.max(30, ms / CHOREO_SPEED);
  return new Promise((resolve) => setTimeout(resolve, scaled));
}

async function waitWhilePaused(runId) {
  while (CHOREO_PAUSED && runId === CHOREO_RUN_ID) {
    await new Promise((r) => setTimeout(r, 80));
  }
}

function pushUndoSnapshot() {
  UNDO_STACK.push(JSON.parse(JSON.stringify(TIMELINE)));
  if (UNDO_STACK.length > 30) UNDO_STACK.shift();
}

function recomputeTimelineStarts() {
  let cursor = 0.0;
  for (const c of TIMELINE.v1) {
    const dur = Math.max(0.25, Number(c.out_sec) - Number(c.in_sec));
    c.duration_sec = Number(dur.toFixed(3));
    c.timeline_start_sec = Number(cursor.toFixed(3));
    cursor += dur;
  }
  return Number(cursor.toFixed(3));
}

function getTotalDuration() {
  return TIMELINE.v1.reduce((acc, c) => acc + (Number(c.duration_sec) || 0), 0);
}

// ─── VIRTUAL GHOST CURSOR ENGINE ────────────────────────────────────────────
function showGhostCursor(visible) {
  const el = document.getElementById("ghost-cursor");
  if (!el) return;
  el.classList.toggle("hidden", !visible);
}

function setCursorTag(text) {
  const el = document.getElementById("cursor-tag");
  if (el) el.textContent = text;
}

function setCursorDragGhost(clipName) {
  const box = document.getElementById("cursor-drag-ghost");
  const txt = document.getElementById("cursor-drag-name");
  if (!box || !txt) return;
  if (clipName) {
    txt.textContent = clipName;
    box.classList.remove("hidden");
  } else {
    box.classList.add("hidden");
  }
}

function triggerCursorClick() {
  const rip = document.getElementById("cursor-ripple");
  if (!rip || CHOREO_SPEED === 0) return;
  rip.classList.remove("click");
  void rip.offsetWidth;
  rip.classList.add("click");
}

async function moveGhostCursorToXY(x, y, label, durationMs = 480) {
  if (CHOREO_SPEED === 0) return;
  const el = document.getElementById("ghost-cursor");
  if (!el) return;
  showGhostCursor(true);
  if (label) setCursorTag(label);
  const scaled = Math.max(90, durationMs / CHOREO_SPEED);
  el.style.transitionDuration = `${scaled}ms`;
  el.style.transform = `translate3d(${Math.round(x)}px, ${Math.round(y)}px, 0)`;
  await new Promise((r) => setTimeout(r, scaled + 20));
}

async function moveGhostCursorToElement(el, label, durationMs = 480, offsetXRatio = 0.5, offsetYRatio = 0.5) {
  if (!el || CHOREO_SPEED === 0) return;
  const rect = el.getBoundingClientRect();
  const tx = rect.left + rect.width * offsetXRatio;
  const ty = rect.top + rect.height * offsetYRatio;
  await moveGhostCursorToXY(tx, ty, label, durationMs);
}

// ─── FLOATING STATUS MICRO-LABELS ───────────────────────────────────────────
function showMicroLabels(text, timelineSec = null) {
  const bar = document.getElementById("tl-micro-label");
  const txt = document.getElementById("tl-micro-text");
  if (bar && txt) {
    txt.textContent = text;
    bar.classList.remove("hidden");
  }

  const badge = document.getElementById("playhead-badge");
  if (badge) {
    const sec = timelineSec !== null ? timelineSec : PLAYHEAD_SEC;
    const leftPx = Math.max(TRACK_LABEL_WIDTH + 90, TRACK_LABEL_WIDTH + sec * PX_PER_SEC);
    badge.textContent = text;
    badge.style.left = `${leftPx}px`;
    badge.classList.remove("hidden");
  }
}

function hidePlayheadBadge() {
  document.getElementById("playhead-badge")?.classList.add("hidden");
}

function appendLog(title, detail, category = "info") {
  const log = document.getElementById("activity-log");
  if (!log) return;
  if (log.querySelector(".empty-hint")) log.innerHTML = "";
  const div = document.createElement("div");
  div.className = `log-entry ${category}`;
  div.innerHTML = `<div class="log-title">${esc(title)}</div><div class="log-detail">${esc(detail)}</div>`;
  log.prepend(div);
}

// ─── PLAYHEAD & LIVE SYNC ───────────────────────────────────────────────────
function setPlayheadSec(sec, instant = false) {
  const maxDur = Math.max(0.1, getTotalDuration());
  PLAYHEAD_SEC = Math.max(0, Math.min(maxDur, Number(sec) || 0));
  const ph = document.getElementById("timeline-playhead");
  if (ph) {
    ph.classList.toggle("scrubbing", instant || CHOREO_SPEED === 0);
    ph.style.left = `${TRACK_LABEL_WIDTH + PLAYHEAD_SEC * PX_PER_SEC}px`;
  }
  document.getElementById("monitor-tc").textContent = fmtTC(PLAYHEAD_SEC, TIMELINE.fps);
  drawProgramMonitorFrame();
}

// ─── RENDER MEDIA POOL ──────────────────────────────────────────────────────
function renderMediaPool() {
  const list = document.getElementById("media-pool-list");
  document.getElementById("pool-count").textContent = `(${MEDIA_POOL.length} sample clips)`;
  const importedIds = new Set(TIMELINE.v1.map((c) => c.clip_id));

  list.innerHTML = MEDIA_POOL.map((c, idx) => {
    const pal = c.palette || ["#1e293b", "#334155", "#f5a623"];
    const grad = `linear-gradient(135deg, ${pal[0]} 0%, ${pal[1]} 58%, ${pal[2]} 100%)`;
    return `
      <div class="pool-card ${importedIds.has(c.id) ? "imported" : ""}" data-pool-id="${esc(c.id)}" onclick="manualAddClipFromPool('${esc(c.id)}')" title="Click to add manually or click 'Watch Auto-Edit Live'">
        <div class="pool-thumb" style="background:${grad};">${c.duration_sec.toFixed(1)}s</div>
        <div class="pool-meta">
          <div class="pool-name">#${idx + 1} ${esc(c.name)}</div>
          <div class="pool-sub">${esc(c.shot_type)}${c.intentional_blur ? `<span class="blur-pill">Moody Blur</span>` : ""}</div>
        </div>
      </div>
    `;
  }).join("");
}

// ─── RENDER TIMELINE (WITH TRUE FLIP SMOOTH REORDER ANIMATION!) ─────────────
function computeAudioTrackAssignments() {
  const trackEnds = [];
  const placed = [];
  for (const clip of TIMELINE.v1) {
    const lead = Math.min(Number(clip.audio_lead_sec) || 0, Number(clip.timeline_start_sec) || 0);
    const aStart = Math.max(0, clip.timeline_start_sec - lead);
    const aEnd = clip.timeline_start_sec + clip.duration_sec;
    let chosen = trackEnds.findIndex((endS) => endS <= aStart + 0.001);
    if (chosen === -1) {
      chosen = trackEnds.length;
      trackEnds.push(aEnd);
    } else {
      trackEnds[chosen] = aEnd;
    }
    placed.push({ track: chosen + 1, clip, aStart, aEnd, lead });
  }
  return placed;
}

function renderRuler(totalDur) {
  const ruler = document.getElementById("ruler-track");
  const maxSec = Math.max(18, Math.ceil(totalDur + 3));
  let html = "";
  for (let s = 0; s <= maxSec; s++) {
    html += `<div class="ruler-tick" style="left:${8 + s * PX_PER_SEC}px;">${String(s).padStart(2, "0")}s</div>`;
  }
  ruler.innerHTML = html;
}

function renderTimelineDOM(options = {}) {
  const { animateFlip = false, movedClipId = null, swapBadge = "", droppedClipId = null } = options;
  const laneV1 = document.getElementById("lane-v1");

  // FLIP STEP 1 (FIRST): Record current screen rect of every existing V1 clip
  const firstRects = new Map();
  if (animateFlip && CHOREO_SPEED !== 0) {
    laneV1.querySelectorAll(".tl-v1-clip").forEach((el) => {
      firstRects.set(el.dataset.clipId, el.getBoundingClientRect());
    });
  }

  const totalDur = recomputeTimelineStarts();
  document.getElementById("tl-total-dur").textContent = `${totalDur.toFixed(1)}s • ${TIMELINE.fps} fps`;
  renderRuler(totalDur);

  if (!TIMELINE.v1.length) {
    laneV1.innerHTML = `<span class="empty-hint" style="padding:0 12px;">Timeline V1 is empty — click <strong>▶ Watch Auto-Edit Live</strong> to see Karya import &amp; animate edits on screen.</span>`;
  } else {
    laneV1.innerHTML = TIMELINE.v1.map((c, idx) => {
      const wPx = Math.max(82, Math.round(c.duration_sec * PX_PER_SEC) - 3);
      const pal = c.palette || ["#1e3a8a", "#2563eb"];
      const chips = [];
      if ((c.zoom || 1) > 1.01) chips.push(`<span class="mini-chip">⊕ ${Number(c.zoom).toFixed(2)}×</span>`);
      if (Math.abs((c.speed || 1) - 1) > 0.02) chips.push(`<span class="mini-chip cyan">⏱ ${Number(c.speed).toFixed(2)}×</span>`);
      if ((c.audio_lead_sec || 0) > 0.02) chips.push(`<span class="mini-chip cyan">♫ J-CUT</span>`);
      if (Math.abs(c.exposure || 0) > 0.01 || Math.abs((c.contrast || 1) - 1) > 0.02) chips.push(`<span class="mini-chip">◐ GRADED</span>`);
      if (c.intentional_blur) chips.push(`<span class="mini-chip green">BLUR KEPT</span>`);

      const callout = (movedClipId && c.clip_id === movedClipId && swapBadge)
        ? `<div class="swap-callout">${esc(swapBadge)}</div>`
        : "";

      return `
        <div class="tl-v1-clip ${c.clip_id === SELECTED_CLIP_ID ? "selected" : ""} ${c.clip_id === droppedClipId ? "just-dropped" : ""}"
             data-clip-id="${esc(c.clip_id)}"
             style="width:${wPx}px; background: linear-gradient(180deg, ${pal[1]} 0%, ${pal[0]} 100%);"
             onclick="selectClip('${esc(c.clip_id)}')">
          ${callout}
          <div class="clip-top-row">
            <span class="clip-title-txt">#${idx + 1} ${esc(c.name.replace(/\.mov$/i, ""))}</span>
            <span class="clip-dur-txt">${c.duration_sec.toFixed(1)}s</span>
          </div>
          <div class="clip-badges">${chips.join("")}</div>
        </div>
      `;
    }).join("");
  }

  // FLIP STEP 2 & 3 (LAST + INVERT + PLAY): Smoothly glide every clip from old position to new position!
  if (animateFlip && CHOREO_SPEED !== 0 && firstRects.size > 0) {
    const durMs = Math.max(260, Math.round(780 / CHOREO_SPEED));
    laneV1.querySelectorAll(".tl-v1-clip").forEach((el) => {
      const cid = el.dataset.clipId;
      const first = firstRects.get(cid);
      if (!first) return;
      const last = el.getBoundingClientRect();
      const dx = first.left - last.left;
      const dy = first.top - last.top;
      if (Math.abs(dx) < 1 && Math.abs(dy) < 1) return;

      const isMoved = cid === movedClipId;
      el.style.transition = "none";
      el.style.transform = `translate3d(${dx}px, ${dy + (isMoved ? -12 : 0)}px, 0) scale(${isMoved ? 1.07 : 1})`;
      if (isMoved) el.classList.add("flip-moving");

      requestAnimationFrame(() => {
        requestAnimationFrame(() => {
          el.style.transition = `transform ${durMs}ms cubic-bezier(0.22, 1, 0.36, 1)`;
          el.style.transform = "translate3d(0, 0, 0) scale(1)";
          setTimeout(() => {
            el.classList.remove("flip-moving");
            el.style.transition = "";
            el.style.transform = "";
            el.querySelector(".swap-callout")?.remove();
          }, durMs + 60);
        });
      });
    });
  }

  // Render V3 Titles
  document.getElementById("lane-v3").innerHTML = TIMELINE.v3_titles.map((t) => {
    const left = 8 + t.start_sec * PX_PER_SEC;
    const width = Math.max(96, t.duration_sec * PX_PER_SEC);
    return `<div class="tl-abs-item v3" style="left:${left}px; width:${width}px;">T • ${esc(t.text)}</div>`;
  }).join("");

  // Render Checkerboarded A1 / A2 Audio Tracks
  const audioPlaced = computeAudioTrackAssignments();
  document.getElementById("lane-a1").innerHTML = audioPlaced
    .filter((a) => a.track === 1)
    .map((a) => {
      const left = 8 + a.aStart * PX_PER_SEC;
      const width = Math.max(40, (a.aEnd - a.aStart) * PX_PER_SEC - 3);
      return `<div class="tl-abs-item a1" style="left:${left}px; width:${width}px;">♫ ${esc(a.clip.name.replace(/\.mov$/i, ""))}</div>`;
    }).join("");

  document.getElementById("lane-a2").innerHTML = audioPlaced
    .filter((a) => a.track >= 2)
    .map((a) => {
      const left = 8 + a.aStart * PX_PER_SEC;
      const width = Math.max(48, (a.aEnd - a.aStart) * PX_PER_SEC - 3);
      return `<div class="tl-abs-item a2" style="left:${left}px; width:${width}px;">↳ J-CUT -${a.lead.toFixed(2)}s • ${esc(a.clip.name.replace(/\.mov$/i, ""))}</div>`;
    }).join("");

  // Render Markers
  document.getElementById("lane-mk").innerHTML = TIMELINE.markers.map((m) => {
    const left = 8 + m.time_sec * PX_PER_SEC;
    return `<span class="tl-marker-pill" style="left:${left}px;" title="${esc(m.comment)}">◆ ${esc(m.name)}</span>`;
  }).join("");

  renderMediaPool();
  hydrateInspector();
  drawProgramMonitorFrame();
}

// ─── INSPECTOR CONTROLS & ANIMATED SLIDER GLIDE ─────────────────────────────
function getSelectedClip() {
  return TIMELINE.v1.find((c) => c.clip_id === SELECTED_CLIP_ID) || null;
}

function selectClip(clipId, movePlayhead = true) {
  SELECTED_CLIP_ID = clipId;
  const clip = getSelectedClip();
  if (clip && movePlayhead) {
    setPlayheadSec(clip.timeline_start_sec + clip.duration_sec * 0.35);
  }
  renderTimelineDOM();
}

function hydrateInspector() {
  const c = getSelectedClip();
  const tag = document.getElementById("inspector-target-tag");
  if (!c) {
    tag.textContent = "No Clip Selected";
    return;
  }
  tag.textContent = c.name.replace(/\.mov$/i, "");
  document.getElementById("sl-zoom").value = (c.zoom ?? 1).toFixed(2);
  document.getElementById("val-zoom").textContent = `${Number(c.zoom ?? 1).toFixed(2)}×`;

  document.getElementById("sl-speed").value = (c.speed ?? 1).toFixed(2);
  document.getElementById("val-speed").textContent = `${Number(c.speed ?? 1).toFixed(2)}×`;

  document.getElementById("sl-jcut").value = (c.audio_lead_sec ?? 0).toFixed(2);
  document.getElementById("val-jcut").textContent = `${Number(c.audio_lead_sec ?? 0).toFixed(2)}s`;

  document.getElementById("sl-exposure").value = (c.exposure ?? 0).toFixed(2);
  document.getElementById("val-exposure").textContent = `${(c.exposure ?? 0) >= 0 ? "+" : ""}${Number(c.exposure ?? 0).toFixed(2)}`;

  document.getElementById("sl-contrast").value = (c.contrast ?? 1).toFixed(2);
  document.getElementById("val-contrast").textContent = Number(c.contrast ?? 1).toFixed(2);

  document.getElementById("sl-temperature").value = (c.temperature ?? 0).toFixed(2);
  document.getElementById("val-temperature").textContent = `${(c.temperature ?? 0) >= 0 ? "+" : ""}${Number(c.temperature ?? 0).toFixed(2)}`;

  document.getElementById("sl-halation").value = (c.halation ?? 0).toFixed(2);
  document.getElementById("val-halation").textContent = Number(c.halation ?? 0).toFixed(2);
}

function onManualSlider(field, val) {
  const c = getSelectedClip();
  if (!c) return;
  c[field] = parseFloat(val);
  hydrateInspector();
  renderTimelineDOM();
}

async function animateSliderDrag(rowId, sliderId, field, targetVal, label) {
  const c = getSelectedClip();
  if (!c) return;
  const row = document.getElementById(rowId);
  const sl = document.getElementById(sliderId);
  const startVal = Number(c[field] ?? sl.value);
  const endVal = Number(targetVal);

  if (CHOREO_SPEED === 0 || !sl) {
    c[field] = endVal;
    hydrateInspector();
    renderTimelineDOM();
    return;
  }

  row?.classList.add("active-control");
  const min = parseFloat(sl.min);
  const max = parseFloat(sl.max);
  const startRatio = (startVal - min) / Math.max(0.0001, max - min);
  const endRatio = (endVal - min) / Math.max(0.0001, max - min);

  await moveGhostCursorToElement(sl, label, 360, Math.max(0.04, Math.min(0.96, startRatio)), 0.5);
  triggerCursorClick();

  const steps = 16;
  const rect = sl.getBoundingClientRect();
  for (let i = 1; i <= steps; i++) {
    const t = i / steps;
    const eased = 1 - Math.pow(1 - t, 3);
    const cur = startVal + (endVal - startVal) * eased;
    c[field] = Number(cur.toFixed(3));
    hydrateInspector();
    drawProgramMonitorFrame();

    const curRatio = startRatio + (endRatio - startRatio) * eased;
    const gx = rect.left + rect.width * Math.max(0.04, Math.min(0.96, curRatio));
    const gy = rect.top + rect.height * 0.5;
    const gc = document.getElementById("ghost-cursor");
    gc.style.transitionDuration = "40ms";
    gc.style.transform = `translate3d(${Math.round(gx)}px, ${Math.round(gy)}px, 0)`;
    await new Promise((r) => setTimeout(r, Math.max(16, Math.round(32 / CHOREO_SPEED))));
  }

  c[field] = endVal;
  renderTimelineDOM();
  await waitMs(180);
  row?.classList.remove("active-control");
}

// ─── LIVE PROGRAM MONITOR CANVAS RENDERER (60 FPS REAL-TIME FX SYNC) ────────
function getClipAtTime(sec) {
  for (const c of TIMELINE.v1) {
    if (sec >= c.timeline_start_sec && sec <= c.timeline_start_sec + c.duration_sec + 0.001) {
      return c;
    }
  }
  return TIMELINE.v1[0] || null;
}

function drawProgramMonitorFrame() {
  const canvas = document.getElementById("program-canvas");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const W = canvas.width;
  const H = canvas.height;

  ctx.save();
  ctx.clearRect(0, 0, W, H);
  ctx.fillStyle = "#06080c";
  ctx.fillRect(0, 0, W, H);

  const clip = getClipAtTime(PLAYHEAD_SEC);
  const hud = document.getElementById("monitor-hud-top");
  const sub = document.getElementById("monitor-subtitle");
  const activeTag = document.getElementById("monitor-active-clip");
  const titleOverlay = document.getElementById("monitor-title-overlay");

  if (!clip) {
    activeTag.textContent = "Timeline Empty";
    hud.innerHTML = "";
    sub.textContent = "Click '▶ Watch Auto-Edit Live' to see Ghost Cursor & Smooth FLIP Timeline Editing";
    titleOverlay.classList.add("hidden");
    // Subtle studio grid idle screen
    ctx.strokeStyle = "rgba(56,189,248,0.08)";
    ctx.lineWidth = 1;
    for (let x = 0; x < W; x += 48) { ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H); ctx.stroke(); }
    for (let y = 0; y < H; y += 48) { ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke(); }
    ctx.fillStyle = "#f5a623";
    ctx.font = "700 22px 'Segoe UI', sans-serif";
    ctx.textAlign = "center";
    ctx.fillText("KARYA'S STUDIO — VISIBLE AUTO-EDITOR READY", W / 2, H / 2 - 10);
    ctx.fillStyle = "#8b96aa";
    ctx.font = "14px 'Segoe UI', sans-serif";
    ctx.fillText("Every import, smooth clip swap, zoom punch-in & color adjustment renders live here", W / 2, H / 2 + 20);
    ctx.restore();
    return;
  }

  activeTag.textContent = `${clip.name} (${clip.shot_type || "Shot"})`;
  const localT = Math.max(0, PLAYHEAD_SEC - clip.timeline_start_sec);
  const progress = Math.min(1, localT / Math.max(0.1, clip.duration_sec));
  const zoom = Number(clip.zoom || 1.0);
  const panY = Number(clip.pan_y || 0);
  const exp = Number(clip.exposure || 0);
  const con = Number(clip.contrast || 1);
  const temp = Number(clip.temperature || 0);
  const sat = Number(clip.saturation || 1);
  const hal = Number(clip.halation || 0);
  const pal = clip.palette || ["#1c2541", "#3a506b", "#f5a623"];

  // Apply real-time Zoom + Pan + Color filter directly on the canvas transform
  const brightPct = Math.round((1 + exp * 1.9) * 100);
  const conPct = Math.round(con * 100);
  const satPct = Math.round(sat * 100);
  const blurPx = clip.intentional_blur ? 1.8 : 0;
  ctx.filter = `brightness(${brightPct}%) contrast(${conPct}%) saturate(${satPct}%)${blurPx ? ` blur(${blurPx}px)` : ""}`;

  ctx.translate(W / 2, H / 2 + panY * 3);
  ctx.scale(zoom, zoom);
  ctx.translate(-W / 2, -H / 2);

  // Rich cinematic background gradient specific to each Indian cinema shot
  const bgGrad = ctx.createLinearGradient(0, 0, W, H);
  bgGrad.addColorStop(0, pal[0]);
  bgGrad.addColorStop(0.55, pal[1]);
  bgGrad.addColorStop(1, pal[2]);
  ctx.fillStyle = bgGrad;
  ctx.fillRect(0, 0, W, H);

  // Scene-specific visual composition so each shot is unmistakably distinct during swaps & zooms!
  const drift = (progress - 0.5) * 32;
  if (clip.clip_id === "clip_01") {
    // Indian courtyard dawn arches + warm lantern glow
    ctx.fillStyle = "rgba(10, 14, 22, 0.55)";
    ctx.fillRect(0, H * 0.68, W, H * 0.32);
    for (let i = 0; i < 3; i++) {
      ctx.strokeStyle = "rgba(255,220,175,0.28)";
      ctx.lineWidth = 5;
      ctx.beginPath();
      ctx.arc(W * (0.25 + i * 0.25) + drift * 0.4, H * 0.52, 95, Math.PI, 0);
      ctx.stroke();
    }
    const lg = ctx.createRadialGradient(W * 0.72, H * 0.55, 8, W * 0.72, H * 0.55, 160);
    lg.addColorStop(0, "rgba(255, 200, 110, 0.92)");
    lg.addColorStop(1, "rgba(255, 160, 60, 0)");
    ctx.fillStyle = lg;
    ctx.fillRect(0, 0, W, H);
  } else if (clip.clip_id === "clip_02") {
    // Steaming kulhad chai cup foreground + blurred arguing silhouettes behind
    ctx.fillStyle = "rgba(15, 10, 8, 0.45)";
    ctx.beginPath(); ctx.arc(W * 0.28 - drift * 0.3, H * 0.36, 48, 0, Math.PI * 2); ctx.fill();
    ctx.beginPath(); ctx.arc(W * 0.74 + drift * 0.3, H * 0.38, 46, 0, Math.PI * 2); ctx.fill();
    // Kulhad cup in center foreground
    ctx.fillStyle = "#b45309";
    ctx.beginPath();
    ctx.moveTo(W * 0.43, H * 0.58); ctx.lineTo(W * 0.57, H * 0.58);
    ctx.lineTo(W * 0.54, H * 0.86); ctx.lineTo(W * 0.46, H * 0.86);
    ctx.closePath(); ctx.fill();
    // Rising animated chai steam waves
    ctx.strokeStyle = "rgba(255, 240, 220, 0.48)";
    ctx.lineWidth = 4;
    for (let s = -1; s <= 1; s++) {
      ctx.beginPath();
      const bx = W * 0.5 + s * 24;
      ctx.moveTo(bx, H * 0.56);
      ctx.bezierCurveTo(bx - 16, H * 0.45 - progress * 25, bx + 18, H * 0.35 - progress * 25, bx - 6, H * 0.22);
      ctx.stroke();
    }
  } else if (clip.clip_id === "clip_03") {
    // Dramatic confrontation close-up silhouette + split rim lighting
    const rim = ctx.createRadialGradient(W * 0.62, H * 0.42, 20, W * 0.52, H * 0.45, 260);
    rim.addColorStop(0, "rgba(245, 158, 11, 0.7)");
    rim.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = rim;
    ctx.fillRect(0, 0, W, H);
    ctx.fillStyle = "rgba(18, 12, 18, 0.82)";
    ctx.beginPath(); ctx.arc(W * 0.5 + drift * 0.2, H * 0.38, 76, 0, Math.PI * 2); ctx.fill();
    ctx.beginPath(); ctx.ellipse(W * 0.5 + drift * 0.2, H * 0.82, 170, 140, 0, Math.PI, 0); ctx.fill();
  } else if (clip.clip_id === "clip_04") {
    // Monsoon street intentional moody blur bokeh + rain streaks
    for (let i = 0; i < 12; i++) {
      const bx = ((i * 97 + progress * 80) % W);
      const by = 80 + (i % 4) * 95;
      const g = ctx.createRadialGradient(bx, by, 4, bx, by, 46);
      g.addColorStop(0, i % 2 === 0 ? "rgba(76, 201, 240, 0.65)" : "rgba(245, 166, 35, 0.58)");
      g.addColorStop(1, "rgba(0,0,0,0)");
      ctx.fillStyle = g;
      ctx.fillRect(bx - 50, by - 50, 100, 100);
    }
    ctx.strokeStyle = "rgba(186, 230, 253, 0.35)";
    ctx.lineWidth = 1.5;
    for (let r = 0; r < 45; r++) {
      const rx = (r * 37 + progress * 220) % W;
      const ry = (r * 61 + progress * 340) % H;
      ctx.beginPath(); ctx.moveTo(rx, ry); ctx.lineTo(rx - 8, ry + 26); ctx.stroke();
    }
  } else {
    // Shot 05 — The Twist Reveal (golden rim-lit photograph & sharp key beam)
    const beam = ctx.createRadialGradient(W * 0.5, H * 0.45, 10, W * 0.5, H * 0.45, 290);
    beam.addColorStop(0, "rgba(255, 205, 95, 0.88)");
    beam.addColorStop(0.5, "rgba(217, 119, 6, 0.28)");
    beam.addColorStop(1, "rgba(0, 0, 0, 0)");
    ctx.fillStyle = beam;
    ctx.fillRect(0, 0, W, H);
    ctx.save();
    ctx.translate(W * 0.5, H * 0.52);
    ctx.rotate(-0.08 + progress * 0.05);
    ctx.fillStyle = "#f5efe6";
    ctx.fillRect(-110, -78, 220, 156);
    ctx.fillStyle = "#1f2937";
    ctx.fillRect(-96, -64, 192, 114);
    ctx.fillStyle = "#f5a623";
    ctx.font = "700 16px 'Segoe UI', sans-serif";
    ctx.textAlign = "center";
    ctx.fillText("TWIST REVEAL FRAME", 0, -2);
    ctx.restore();
  }

  ctx.restore();

  // Warmth / Halation overlay pass (post-transform so it grades the whole frame cleanly)
  if (Math.abs(temp) > 0.005) {
    ctx.fillStyle = temp > 0
      ? `rgba(255, 155, 60, ${Math.min(0.28, temp * 1.4)})`
      : `rgba(60, 155, 255, ${Math.min(0.28, -temp * 1.4)})`;
    ctx.fillRect(0, 0, W, H);
  }
  if (hal > 0.01) {
    const hg = ctx.createRadialGradient(W * 0.5, H * 0.5, W * 0.15, W * 0.5, H * 0.5, W * 0.65);
    hg.addColorStop(0, `rgba(255, 196, 120, ${hal * 0.55})`);
    hg.addColorStop(1, "rgba(255, 120, 40, 0)");
    ctx.fillStyle = hg;
    ctx.fillRect(0, 0, W, H);
  }

  // Cinema 2.39:1 letterbox bars + zoom framing guide when zoomed
  ctx.fillStyle = "rgba(0,0,0,0.86)";
  ctx.fillRect(0, 0, W, 34);
  ctx.fillRect(0, H - 34, W, 34);

  if (zoom > 1.01) {
    ctx.strokeStyle = "rgba(245, 166, 35, 0.72)";
    ctx.lineWidth = 2;
    ctx.setLineDash([8, 6]);
    ctx.strokeRect(22, 44, W - 44, H - 88);
    ctx.setLineDash([]);
  }

  // Update Live HUD chips
  const chips = [
    `<span class="hud-chip">${esc(clip.prop_label || clip.shot_type)}</span>`,
  ];
  if (zoom > 1.01) chips.push(`<span class="hud-chip amber">ZOOM ${zoom.toFixed(2)}×</span>`);
  if (Math.abs((clip.speed || 1) - 1) > 0.02) chips.push(`<span class="hud-chip cyan">SPEED ${(clip.speed).toFixed(2)}× (RETIME CHECK)</span>`);
  if ((clip.audio_lead_sec || 0) > 0.02) chips.push(`<span class="hud-chip cyan">J-CUT A2 -${(clip.audio_lead_sec).toFixed(2)}s</span>`);
  if (Math.abs(exp) > 0.01 || Math.abs(con - 1) > 0.02) chips.push(`<span class="hud-chip amber">GRADE EV ${exp >= 0 ? "+" : ""}${exp.toFixed(2)} • C ${con.toFixed(2)}</span>`);
  if (clip.intentional_blur) chips.push(`<span class="hud-chip cyan">INTENTIONAL BLUR KEPT</span>`);
  hud.innerHTML = chips.join("");

  sub.textContent = clip.dialogue_snippet || clip.story_role || "";

  // Check active V3 Title Card overlay
  const activeTitle = TIMELINE.v3_titles.find(
    (t) => PLAYHEAD_SEC >= t.start_sec && PLAYHEAD_SEC <= t.start_sec + t.duration_sec
  );
  if (activeTitle) {
    titleOverlay.textContent = activeTitle.text;
    titleOverlay.classList.remove("hidden");
  } else {
    titleOverlay.classList.add("hidden");
  }

  // Live A1 / A2 Audio meters reacting to playhead + J-cut pre-lap!
  const a1Level = 28 + Math.abs(Math.sin(PLAYHEAD_SEC * 7.5)) * 55;
  const inJcut = computeAudioTrackAssignments().some(
    (a) => a.track >= 2 && PLAYHEAD_SEC >= a.aStart && PLAYHEAD_SEC <= a.aEnd
  );
  const a2Level = inJcut ? (38 + Math.abs(Math.cos(PLAYHEAD_SEC * 9.2)) * 52) : 8;
  document.getElementById("meter-a1").style.height = `${Math.round(a1Level)}%`;
  document.getElementById("meter-a2").style.height = `${Math.round(a2Level)}%`;
}

// ─── EXECUTE ATOMIC CHOREOGRAPHY ACTIONS (VISIBLE ON-SCREEN!) ────────────────
async function executeAction(action) {
  const kind = action.kind;
  showMicroLabels(action.micro_label);

  if (kind === "import_clip") {
    const src = MEDIA_POOL.find((c) => c.id === action.clip_id);
    if (!src) return;
    pushUndoSnapshot();

    const poolEl = document.querySelector(`.pool-card[data-pool-id="${src.id}"]`);
    if (poolEl && CHOREO_SPEED !== 0) {
      await moveGhostCursorToElement(poolEl, `Picking up ${src.name}`, 360);
      triggerCursorClick();
      poolEl.classList.add("picking-up");
      setCursorDragGhost(src.name);
      await waitMs(150);

      const laneV1 = document.getElementById("lane-v1");
      const laneRect = laneV1.getBoundingClientRect();
      const targetX = Math.min(laneRect.right - 90, laneRect.left + 20 + TIMELINE.v1.length * 145);
      const targetY = laneRect.top + laneRect.height * 0.5;
      await moveGhostCursorToXY(targetX, targetY, action.micro_label, 420);
      triggerCursorClick();
      poolEl.classList.remove("picking-up");
      setCursorDragGhost("");
    }

    const newClip = {
      ...src,
      clip_id: src.id,
      source_duration_sec: src.duration_sec,
      in_sec: Number(action.in_sec ?? 0),
      out_sec: Number(action.out_sec ?? src.duration_sec),
      zoom: 1.0,
      pan_y: 0,
      speed: 1.0,
      audio_lead_sec: 0.0,
      exposure: 0.0,
      contrast: 1.0,
      temperature: 0.0,
      saturation: 1.0,
      halation: 0.0,
    };
    TIMELINE.v1.push(newClip);
    SELECTED_CLIP_ID = newClip.clip_id;
    renderTimelineDOM({ droppedClipId: newClip.clip_id });
    setPlayheadSec(newClip.timeline_start_sec + newClip.duration_sec * 0.25);
    showMicroLabels(action.micro_label, newClip.timeline_start_sec + newClip.duration_sec * 0.5);
    appendLog(action.micro_label, action.detail, "info");
    await waitMs(220);
  } else if (kind === "reorder_clip") {
    const fromIdx = TIMELINE.v1.findIndex((c) => c.clip_id === action.clip_id);
    if (fromIdx === -1) return;
    pushUndoSnapshot();

    const clipObj = TIMELINE.v1[fromIdx];
    const targetIdx = Math.max(0, Math.min(TIMELINE.v1.length - 1, Number(action.to_index)));
    const fromEl = document.querySelector(`.tl-v1-clip[data-clip-id="${clipObj.clip_id}"]`);
    const destClip = TIMELINE.v1[targetIdx];
    const destEl = destClip ? document.querySelector(`.tl-v1-clip[data-clip-id="${destClip.clip_id}"]`) : null;

    if (fromEl && CHOREO_SPEED !== 0) {
      await moveGhostCursorToElement(fromEl, `Grabbing ${clipObj.name}`, 380);
      triggerCursorClick();
      setCursorDragGhost(`${action.badge_tag || "MOVE"} • ${clipObj.name}`);
      await waitMs(140);
      if (destEl) {
        await moveGhostCursorToElement(destEl, action.micro_label, 520, targetIdx === 0 ? 0.25 : 0.75, 0.45);
      }
      triggerCursorClick();
      setCursorDragGhost("");
    }

    // Mutate real timeline array & trigger FLIP smooth slide/swap animation!
    const [moved] = TIMELINE.v1.splice(fromIdx, 1);
    TIMELINE.v1.splice(targetIdx, 0, moved);
    SELECTED_CLIP_ID = moved.clip_id;
    renderTimelineDOM({
      animateFlip: true,
      movedClipId: moved.clip_id,
      swapBadge: action.badge_tag || `#${fromIdx + 1} → #${targetIdx + 1}`,
    });
    setPlayheadSec(moved.timeline_start_sec + moved.duration_sec * 0.3);
    showMicroLabels(action.micro_label, moved.timeline_start_sec + moved.duration_sec * 0.5);
    appendLog(action.micro_label, action.detail, "reorder");
    await waitMs(920);
  } else if (kind === "trim_clip") {
    const clip = TIMELINE.v1.find((c) => c.clip_id === action.clip_id);
    if (!clip) return;
    pushUndoSnapshot();
    SELECTED_CLIP_ID = clip.clip_id;
    const clipEl = document.querySelector(`.tl-v1-clip[data-clip-id="${clip.clip_id}"]`);
    if (clipEl) await moveGhostCursorToElement(clipEl, action.micro_label, 380, 0.9, 0.5);
    triggerCursorClick();
    clip.in_sec = Number(action.in_sec ?? clip.in_sec);
    clip.out_sec = Number(action.out_sec ?? clip.out_sec);
    renderTimelineDOM({ animateFlip: true, movedClipId: clip.clip_id, swapBadge: "TRIM PACING" });
    setPlayheadSec(clip.timeline_start_sec + clip.duration_sec * 0.5);
    showMicroLabels(action.micro_label, clip.timeline_start_sec + clip.duration_sec * 0.5);
    appendLog(action.micro_label, action.detail, "effect");
    await waitMs(520);
  } else if (kind === "apply_zoom") {
    const clip = TIMELINE.v1.find((c) => c.clip_id === action.clip_id);
    if (!clip) return;
    pushUndoSnapshot();
    SELECTED_CLIP_ID = clip.clip_id;
    renderTimelineDOM();
    setPlayheadSec(clip.timeline_start_sec + clip.duration_sec * 0.45);
    showMicroLabels(action.micro_label, clip.timeline_start_sec + clip.duration_sec * 0.45);
    clip.pan_y = Number(action.pan_y ?? 0);
    await animateSliderDrag("row-zoom", "sl-zoom", "zoom", Number(action.zoom), action.micro_label);
    appendLog(action.micro_label, action.detail, "effect");
  } else if (kind === "apply_speed") {
    const clip = TIMELINE.v1.find((c) => c.clip_id === action.clip_id);
    if (!clip) return;
    pushUndoSnapshot();
    SELECTED_CLIP_ID = clip.clip_id;
    renderTimelineDOM();
    setPlayheadSec(clip.timeline_start_sec + clip.duration_sec * 0.5);
    showMicroLabels(action.micro_label, clip.timeline_start_sec + clip.duration_sec * 0.5);
    await animateSliderDrag("row-speed", "sl-speed", "speed", Number(action.speed), action.micro_label);
    appendLog(action.micro_label, action.detail, "effect");
  } else if (kind === "apply_jcut") {
    const clip = TIMELINE.v1.find((c) => c.clip_id === action.clip_id);
    if (!clip) return;
    pushUndoSnapshot();
    SELECTED_CLIP_ID = clip.clip_id;
    const minIn = Number(action.ensure_min_in_sec || 0);
    if (minIn > (clip.in_sec || 0)) {
      clip.in_sec = Math.min(minIn, Math.max(0, clip.out_sec - 0.5));
    }
    renderTimelineDOM();
    setPlayheadSec(Math.max(0, clip.timeline_start_sec - 0.2));
    showMicroLabels(action.micro_label, clip.timeline_start_sec);
    await animateSliderDrag("row-jcut", "sl-jcut", "audio_lead_sec", Number(action.audio_lead_sec), action.micro_label);
    appendLog(action.micro_label, action.detail, "effect");
  } else if (kind === "apply_color") {
    const clip = TIMELINE.v1.find((c) => c.clip_id === action.clip_id);
    if (!clip) return;
    pushUndoSnapshot();
    SELECTED_CLIP_ID = clip.clip_id;
    renderTimelineDOM();
    setPlayheadSec(clip.timeline_start_sec + clip.duration_sec * 0.5);
    showMicroLabels(action.micro_label, clip.timeline_start_sec + clip.duration_sec * 0.5);
    if (action.exposure !== undefined) {
      await animateSliderDrag("row-exposure", "sl-exposure", "exposure", action.exposure, "Adjusting Exposure...");
    }
    if (action.contrast !== undefined) {
      await animateSliderDrag("row-contrast", "sl-contrast", "contrast", action.contrast, "Balancing Contrast...");
    }
    if (action.temperature !== undefined) {
      await animateSliderDrag("row-temperature", "sl-temperature", "temperature", action.temperature, "Warming Highlights...");
    }
    if (action.halation !== undefined) {
      await animateSliderDrag("row-halation", "sl-halation", "halation", action.halation, "Adding Subtle Halation...");
    }
    if (action.saturation !== undefined) clip.saturation = Number(action.saturation);
    renderTimelineDOM();
    appendLog(action.micro_label, action.detail, "effect");
  } else if (kind === "add_title") {
    pushUndoSnapshot();
    const anchor = TIMELINE.v1.find((c) => c.clip_id === action.after_clip_id);
    const startSec = anchor ? anchor.timeline_start_sec + anchor.duration_sec : 0;
    const laneV3 = document.getElementById("lane-v3");
    if (laneV3) {
      const r = laneV3.getBoundingClientRect();
      await moveGhostCursorToXY(r.left + 12 + startSec * PX_PER_SEC, r.top + r.height * 0.5, action.micro_label, 380);
      triggerCursorClick();
    }
    TIMELINE.v3_titles.push({
      start_sec: Number(startSec.toFixed(3)),
      duration_sec: Number(action.duration_sec || 1.5),
      text: action.title_text || "TITLE",
    });
    renderTimelineDOM();
    setPlayheadSec(startSec + 0.4);
    showMicroLabels(action.micro_label, startSec + 0.4);
    appendLog(action.micro_label, action.detail, "marker");
    await waitMs(480);
  } else if (kind === "add_marker") {
    pushUndoSnapshot();
    const anchor = TIMELINE.v1.find((c) => c.clip_id === action.clip_id);
    const tSec = anchor ? anchor.timeline_start_sec + anchor.duration_sec * 0.35 : 0;
    const laneMk = document.getElementById("lane-mk");
    if (laneMk) {
      const r = laneMk.getBoundingClientRect();
      await moveGhostCursorToXY(r.left + 14 + tSec * PX_PER_SEC, r.top + r.height * 0.5, action.micro_label, 360);
      triggerCursorClick();
    }
    TIMELINE.markers.push({
      time_sec: Number(tSec.toFixed(3)),
      name: action.marker_name || "Note",
      comment: action.comment || "",
      color: action.marker_color || "CYAN",
    });
    renderTimelineDOM();
    setPlayheadSec(tSec);
    showMicroLabels(action.micro_label, tSec);
    appendLog(action.micro_label, action.detail, "marker");
    await waitMs(380);
  }
}

// ─── CHOREOGRAPHY ORCHESTRATOR (WATCH LIVE / PAUSE / STEP) ──────────────────
async function fetchPlan() {
  const mode = document.getElementById("choreo-mode").value;
  const story_prompt = document.getElementById("story-prompt").value.trim();
  const res = await fetch("/api/choreography/plan", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mode, story_prompt, clips: MEDIA_POOL }),
  });
  return await res.json();
}

function updateStepCounter() {
  document.getElementById("step-counter").textContent = `${CHOREO_CURSOR} / ${CHOREO_QUEUE.length}`;
}

async function startVisibleChoreography() {
  CHOREO_RUN_ID += 1;
  const runId = CHOREO_RUN_ID;
  MONITOR_PLAYING = false;
  CHOREO_PAUSED = false;

  // Fresh clean slate so the user sees every clip imported & animated from scratch
  TIMELINE = {
    name: `Karya_VisibleEdit_${document.getElementById("choreo-mode").value}`,
    fps: 24,
    v1: [],
    v3_titles: [],
    markers: [],
  };
  UNDO_STACK = [];
  SELECTED_CLIP_ID = null;
  document.getElementById("activity-log").innerHTML = "";
  renderTimelineDOM();
  setPlayheadSec(0, true);

  const plan = await fetchPlan();
  if (!plan.ok) return;

  CHOREO_QUEUE = plan.actions || [];
  CHOREO_CURSOR = 0;
  CHOREO_RUNNING = true;
  document.getElementById("btn-pause-choreo").disabled = false;
  document.getElementById("btn-pause-choreo").textContent = "⏸ Pause";
  updateStepCounter();

  for (let i = 0; i < CHOREO_QUEUE.length; i++) {
    if (runId !== CHOREO_RUN_ID) return;
    await waitWhilePaused(runId);
    if (runId !== CHOREO_RUN_ID) return;

    CHOREO_CURSOR = i + 1;
    updateStepCounter();
    await executeAction(CHOREO_QUEUE[i]);
  }

  if (runId !== CHOREO_RUN_ID) return;
  CHOREO_RUNNING = false;
  document.getElementById("btn-pause-choreo").disabled = true;
  showGhostCursor(false);
  showMicroLabels(`✓ Choreography Complete (${CHOREO_QUEUE.length} visible edits) — Scrub timeline, edit manually, or Export XML/OTIO for Resolve 21.1`, 0);
  setPlayheadSec(0);
  setTimeout(hidePlayheadBadge, 3200);
}

function togglePauseChoreography() {
  if (!CHOREO_RUNNING) return;
  CHOREO_PAUSED = !CHOREO_PAUSED;
  document.getElementById("btn-pause-choreo").textContent = CHOREO_PAUSED ? "▶ Resume" : "⏸ Pause";
  if (CHOREO_PAUSED) showMicroLabels("⏸ Paused — inspect timeline, tweak sliders manually, or click Resume / Step");
}

async function stepSingleAction() {
  if (!CHOREO_QUEUE.length || CHOREO_CURSOR >= CHOREO_QUEUE.length) {
    TIMELINE.v1 = [];
    TIMELINE.v3_titles = [];
    TIMELINE.markers = [];
    document.getElementById("activity-log").innerHTML = "";
    renderTimelineDOM();
    const plan = await fetchPlan();
    if (!plan.ok) return;
    CHOREO_QUEUE = plan.actions || [];
    CHOREO_CURSOR = 0;
  }
  CHOREO_PAUSED = true;
  CHOREO_RUNNING = false;
  const act = CHOREO_QUEUE[CHOREO_CURSOR];
  CHOREO_CURSOR += 1;
  updateStepCounter();
  await executeAction(act);
  if (CHOREO_CURSOR >= CHOREO_QUEUE.length) {
    showGhostCursor(false);
    showMicroLabels("✓ All steps executed — Export XML/OTIO for Resolve 21.1");
  }
}

function setChoreoSpeed(spd) {
  CHOREO_SPEED = Number(spd);
  document.querySelectorAll(".spd-btn").forEach((b) => {
    b.classList.toggle("active", Number(b.dataset.speed) === CHOREO_SPEED);
  });
}

// ─── MANUAL CONTROLS, UNDO, RESET & PLAYBACK ────────────────────────────────
function manualAddClipFromPool(clipId) {
  const src = MEDIA_POOL.find((c) => c.id === clipId);
  if (!src || TIMELINE.v1.some((c) => c.clip_id === clipId)) {
    if (src) selectClip(clipId);
    return;
  }
  pushUndoSnapshot();
  TIMELINE.v1.push({
    ...src,
    clip_id: src.id,
    source_duration_sec: src.duration_sec,
    in_sec: 0,
    out_sec: src.duration_sec,
    zoom: 1, pan_y: 0, speed: 1, audio_lead_sec: 0,
    exposure: 0, contrast: 1, temperature: 0, saturation: 1, halation: 0,
  });
  SELECTED_CLIP_ID = src.id;
  renderTimelineDOM({ droppedClipId: src.id });
  appendLog(`Manual import: ${src.name}`, "User manually added clip from Media Pool.", "info");
}

function manualMoveSelected(dir) {
  const idx = TIMELINE.v1.findIndex((c) => c.clip_id === SELECTED_CLIP_ID);
  const target = idx + dir;
  if (idx === -1 || target < 0 || target >= TIMELINE.v1.length) return;
  pushUndoSnapshot();
  const [moved] = TIMELINE.v1.splice(idx, 1);
  TIMELINE.v1.splice(target, 0, moved);
  renderTimelineDOM({ animateFlip: true, movedClipId: moved.clip_id, swapBadge: `#${idx + 1} → #${target + 1}` });
  setPlayheadSec(moved.timeline_start_sec + moved.duration_sec * 0.25);
  showMicroLabels(`Manual swap: ${moved.name} moved to #${target + 1}`, moved.timeline_start_sec);
}

function undoAction() {
  if (!UNDO_STACK.length) return;
  CHOREO_RUN_ID += 1;
  CHOREO_RUNNING = false;
  showGhostCursor(false);
  TIMELINE = UNDO_STACK.pop();
  renderTimelineDOM({ animateFlip: true });
  showMicroLabels("↶ Reverted last timeline step");
}

function resetTimeline() {
  CHOREO_RUN_ID += 1;
  CHOREO_RUNNING = false;
  CHOREO_PAUSED = false;
  CHOREO_QUEUE = [];
  CHOREO_CURSOR = 0;
  MONITOR_PLAYING = false;
  showGhostCursor(false);
  hidePlayheadBadge();
  document.getElementById("tl-micro-label")?.classList.add("hidden");
  document.getElementById("btn-pause-choreo").disabled = true;
  TIMELINE = { name: "Karya_Visible_Edit", fps: 24, v1: [], v3_titles: [], markers: [] };
  UNDO_STACK = [];
  SELECTED_CLIP_ID = null;
  document.getElementById("activity-log").innerHTML = `<div class="empty-hint">Timeline reset cleanly. Click <strong>▶ Watch Auto-Edit Live</strong> to run again.</div>`;
  updateStepCounter();
  renderTimelineDOM();
  setPlayheadSec(0, true);
}

function toggleMonitorPlayback() {
  if (!TIMELINE.v1.length) return;
  MONITOR_PLAYING = !MONITOR_PLAYING;
  LAST_RAF_TS = performance.now();
  if (MONITOR_PLAYING) requestAnimationFrame(playbackLoop);
}

function playbackLoop(ts) {
  if (!MONITOR_PLAYING) return;
  const dt = Math.min(0.1, (ts - LAST_RAF_TS) / 1000);
  LAST_RAF_TS = ts;
  const total = getTotalDuration();
  if (PLAYHEAD_SEC + dt >= total) {
    setPlayheadSec(0, true);
  } else {
    setPlayheadSec(PLAYHEAD_SEC + dt, true);
  }
  requestAnimationFrame(playbackLoop);
}

function nudgePlayhead(delta) {
  setPlayheadSec(PLAYHEAD_SEC + delta, true);
}

// ─── REAL GATE 1 EXPORT TO DAVINCI RESOLVE STUDIO 21.1 ──────────────────────
async function exportToResolve() {
  if (!TIMELINE.v1.length) {
    alert("Timeline is empty — click '▶ Watch Auto-Edit Live' first.");
    return;
  }
  const res = await fetch("/api/export/resolve", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ timeline: TIMELINE }),
  });
  const data = await res.json();
  if (!data.ok) {
    alert(`Export error: ${data.error}`);
    return;
  }
  LAST_EXPORT_XML = data.xml_preview || "";
  LAST_EXPORT_NAME = `${data.sequence_name || "Karya_Edit"}.xml`;

  const otioNote = data.otio?.ok
    ? `OTIO (.otio) also exported via opentimelineio ${data.otio.otio_version} (${data.otio.track_count} tracks)`
    : `OTIO skipped in bare env (${data.otio?.error || "install .venv_core for .otio"})`;

  document.getElementById("export-meta").innerHTML = `
    <strong>FCP7 XML (xmeml v5) generated:</strong> <code>${esc(data.xml_path)}</code><br/>
    <strong>OpenTimelineIO:</strong> ${esc(otioNote)}<br/>
    <strong>Honest Round-Trip Scope:</strong> Hard cuts, source in/out, Windows file:// URIs, checkerboarded A1/A2 J-cuts, and Karya rationale markers round-trip cleanly. Zoom/color/slow-mo suggestions are exported as Resolve timeline markers for native finishing inside DaVinci Resolve Studio 21.1.
  `;
  document.getElementById("export-xml-code").textContent = LAST_EXPORT_XML;
  document.getElementById("export-modal").classList.remove("hidden");
}

function closeExportModal() {
  document.getElementById("export-modal").classList.add("hidden");
}

function downloadExportXml() {
  const blob = new Blob([LAST_EXPORT_XML], { type: "application/xml" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = LAST_EXPORT_NAME;
  a.click();
  URL.revokeObjectURL(a.href);
}

function copyExportXml() {
  navigator.clipboard?.writeText(LAST_EXPORT_XML);
}

// ─── RULER SCRUBBING, SHORTCUTS & BOOT ──────────────────────────────────────
function bindTimelineScrubbing() {
  const ruler = document.getElementById("ruler-track");
  let dragging = false;
  const scrubFromEvent = (e) => {
    const r = ruler.getBoundingClientRect();
    const x = Math.max(0, e.clientX - r.left - 8);
    setPlayheadSec(x / PX_PER_SEC, true);
  };
  ruler.addEventListener("mousedown", (e) => { dragging = true; scrubFromEvent(e); });
  window.addEventListener("mousemove", (e) => { if (dragging) scrubFromEvent(e); });
  window.addEventListener("mouseup", () => { dragging = false; });
}

window.addEventListener("keydown", (e) => {
  const tag = (e.target.tagName || "").toLowerCase();
  if (tag === "input" || tag === "textarea" || tag === "select") return;
  if (e.code === "Space") { e.preventDefault(); toggleMonitorPlayback(); }
  else if (e.key.toLowerCase() === "j") nudgePlayhead(-1);
  else if (e.key.toLowerCase() === "k") { MONITOR_PLAYING = false; }
  else if (e.key.toLowerCase() === "l") nudgePlayhead(1);
  else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") { e.preventDefault(); undoAction(); }
});

document.addEventListener("DOMContentLoaded", async () => {
  bindTimelineScrubbing();
  bindFloatingDockDrag();
  try {
    const [hRes, cRes] = await Promise.all([fetch("/api/health"), fetch("/api/demo-clips")]);
    const health = await hRes.json();
    const clips = await cRes.json();
    if (health?.resolve_host?.installed_detected) {
      document.getElementById("led-resolve").classList.replace("warn", "online");
      document.getElementById("resolve-status-text").textContent = "Resolve 21.1 Detected";
    }
    MEDIA_POOL = clips.clips || [];
  } catch (e) {}

  await refreshFloatingLinks();
  await refreshVaultBadge();
  renderTimelineDOM();
  setPlayheadSec(0, true);
});

// ─── TWO-TIER FLOATING LINK DOCK & AUTONOMOUS DIRECTOR (30s / 1m / 2m) ──────
let AUTO_TARGET_DURATION = 60;
let LAST_AUTO_LUT_PATH = null;

function toggleFloatingDock() {
  const dock = document.getElementById("floating-dock");
  if (!dock) return;
  dock.classList.toggle("hidden");
  dock.classList.remove("collapsed");
  const btn = document.getElementById("fd-collapse-btn");
  if (btn) btn.textContent = "—";
}

function toggleDockCollapse() {
  const dock = document.getElementById("floating-dock");
  const btn = document.getElementById("fd-collapse-btn");
  if (!dock) return;
  const collapsed = dock.classList.toggle("collapsed");
  if (btn) btn.textContent = collapsed ? "+" : "—";
}

function bindFloatingDockDrag() {
  const dock = document.getElementById("floating-dock");
  const handle = document.getElementById("fd-drag-handle");
  if (!dock || !handle) return;
  let dragging = false, startX = 0, startY = 0, origLeft = 0, origTop = 0;

  handle.addEventListener("mousedown", (e) => {
    if (e.target.closest("button")) return;
    dragging = true;
    const rect = dock.getBoundingClientRect();
    dock.style.right = "auto";
    dock.style.left = `${rect.left}px`;
    dock.style.top = `${rect.top}px`;
    startX = e.clientX;
    startY = e.clientY;
    origLeft = rect.left;
    origTop = rect.top;
    e.preventDefault();
  });
  window.addEventListener("mousemove", (e) => {
    if (!dragging) return;
    const nx = Math.max(8, Math.min(window.innerWidth - 140, origLeft + (e.clientX - startX)));
    const ny = Math.max(8, Math.min(window.innerHeight - 60, origTop + (e.clientY - startY)));
    dock.style.left = `${nx}px`;
    dock.style.top = `${ny}px`;
  });
  window.addEventListener("mouseup", () => { dragging = false; });
}

function selectAutoDuration(secs) {
  AUTO_TARGET_DURATION = Number(secs) || 60;
  document.querySelectorAll(".dur-btn").forEach((b) => {
    b.classList.toggle("active", Number(b.dataset.dur) === AUTO_TARGET_DURATION);
  });
}

async function refreshFloatingLinks() {
  try {
    const res = await fetch("/api/links");
    const data = await res.json();
    if (!data.ok) return;
    renderLinkTierList("fd-temp-list", data.temporary || [], "No temporary folders linked yet. Link raw footage / audio or click '✨ Demo Links'.");
    renderLinkTierList("fd-perm-list", data.permanent || [], "No permanent vault links saved yet (LUTs, Transitions, SFX, Primary BGM).");
    const cnt = document.getElementById("fd-perm-count");
    if (cnt) cnt.textContent = `${data.permanent_count || 0} saved`;
  } catch (e) {}
}

function renderLinkTierList(elId, items, emptyMsg) {
  const box = document.getElementById(elId);
  if (!box) return;
  if (!items.length) {
    box.innerHTML = `<div class="empty-hint" style="padding:6px;">${esc(emptyMsg)}</div>`;
    return;
  }
  box.innerHTML = items.map((lk) => {
    const badge = lk.exists_on_disk ? `${lk.total_assets} files` : (lk.is_demo_virtual ? "demo path" : "linked");
    return `
      <div class="fd-item">
        <span class="fd-cat-chip">${esc(lk.category.replace("_", " "))}</span>
        <div class="fd-item-main">
          <div class="fd-item-lbl">${esc(lk.label)} <small style="color:var(--text-2);font-weight:400;">(${esc(badge)})</small></div>
          <div class="fd-item-path" title="${esc(lk.path)}">${esc(lk.path)}</div>
        </div>
        <button class="btn-xs" onclick="removeTierLink(${Number(lk.id)})" title="Remove link (zero files deleted on disk)">✕</button>
      </div>
    `;
  }).join("");
}

async function addTierLink(tier) {
  const catEl = document.getElementById(tier === "permanent" ? "fd-perm-cat" : "fd-temp-cat");
  const pathEl = document.getElementById(tier === "permanent" ? "fd-perm-path" : "fd-temp-path");
  const rawPath = (pathEl?.value || "").trim();
  if (!rawPath) {
    alert("Enter or paste a folder/file path to link (zero-copy — original files stay untouched).");
    return;
  }
  const res = await fetch("/api/links", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ tier, category: catEl.value, path: rawPath }),
  });
  const data = await res.json();
  if (!data.ok) {
    alert(data.error || "Failed to add link.");
    return;
  }
  pathEl.value = "";
  await refreshFloatingLinks();
  appendLog(`Linked (${tier.toUpperCase()})`, `${data.link.category_label}: ${data.link.path} (zero-copy)`, "effect");
}

async function removeTierLink(linkId) {
  await fetch("/api/links/remove", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ id: linkId }),
  });
  await refreshFloatingLinks();
}

async function resetTemporaryLinks() {
  const res = await fetch("/api/links/reset-temp", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
  const data = await res.json();
  await refreshFloatingLinks();
  const bp = document.getElementById("fd-blueprint");
  if (bp) {
    bp.classList.remove("hidden");
    bp.innerHTML = `<strong>Safe Reset Complete:</strong> ${esc(data.message || "Temporary links cleared; Permanent Vault & disk files untouched.")}`;
  }
  appendLog("Safe Reset (Temp Links)", data.message || "Cleared temporary links only; permanent vault preserved.", "marker");
}

async function seedDemoLinks() {
  await fetch("/api/links/seed-demo", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
  await refreshFloatingLinks();
  appendLog("Demo Vault & Raw Folder Linked", "Loaded sample Permanent Vault (LUTs, Transitions, SFX, Primary BGM) + Temporary Raw Footage & Session Audio.", "marker");
}

function dropAllDirectToTimeline() {
  if (!MEDIA_POOL.length) return;
  if (CHOREO_RUNNING) return;
  pushUndoSnapshot();
  TIMELINE.v1 = [];
  TIMELINE.v3_titles = [];
  TIMELINE.markers = [];
  MEDIA_POOL.forEach((src) => {
    TIMELINE.v1.push({
      clip_id: src.id,
      name: src.name,
      source_path: src.source_path,
      source_duration_sec: Number(src.duration_sec || 3.0),
      in_sec: 0.0,
      out_sec: Number(src.duration_sec || 3.0),
      zoom: 1.0,
      pan_y: 0.0,
      speed: 1.0,
      audio_lead_sec: 0.0,
      exposure: 0.0,
      contrast: 1.0,
      temperature: 0.0,
      saturation: 1.0,
      halation: 0.0,
      fps: Number(src.fps || 24),
      width: Number(src.width || 1920),
      height: Number(src.height || 1080),
      audio_channels: Number(src.audio_channels || 2),
      audio_channel_layout: src.audio_channel_layout || "stereo",
      palette: src.palette || ["#1c2432", "#3a4d66", "#d49a52"],
      shot_type: src.shot_type || "Clip",
      prop_label: src.prop_label || "",
      dialogue_snippet: src.dialogue_snippet || "",
      intentional_blur: Boolean(src.intentional_blur),
    });
  });
  recomputeTimelineStarts();
  SELECTED_CLIP_ID = TIMELINE.v1[0]?.clip_id || null;
  renderTimelineDOM();
  setPlayheadSec(0, true);
  showMicroLabels("Direct-to-Timeline Intake: All clips placed straight onto V1", 0);
  appendLog("Direct → V1 Intake", "Bypassed manual Media Pool staging and placed clips straight onto V1 timeline.", "import");
}

async function runAutonomousDiscoveryLive() {
  if (CHOREO_RUNNING) return;
  const mode = document.getElementById("fd-auto-mode")?.value || "auto_discover";
  const prompt = document.getElementById("story-prompt")?.value || "";

  const res = await fetch("/api/autonomous/plan", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      target_duration_sec: AUTO_TARGET_DURATION,
      creative_mode: mode,
      story_prompt: prompt,
    }),
  });
  const data = await res.json();
  if (!data.ok) {
    alert(data.error || "Autonomous planning failed.");
    return;
  }

  const bp = data.autonomous_blueprint;
  const assets = bp.linked_assets_used || {};
  LAST_AUTO_LUT_PATH = assets.lut?.path || null;

  const bpEl = document.getElementById("fd-blueprint");
  const stages = data.pipeline_run?.stages || [];
  if (bpEl) {
    bpEl.classList.remove("hidden");
    const stageHtml = stages.map((st) => `
      <div class="pipe-chip" title="${esc(st.engine_used)} — ${esc(st.detail)}">
        <span>${esc(st.stage_id.toUpperCase())}${st.uses_gpu ? " [GPU]" : ""}</span>
        <span class="st ${esc(st.status)}">${esc(st.status)}</span>
      </div>
    `).join("");
    bpEl.innerHTML = `
      <strong>${esc(bp.preset_label)}</strong> — <em>6-Stage Specialized Pipeline (12 GB VRAM Serialized)</em><br/>
      ${esc(bp.rationale)}<br/>
      <small>
        Source: ${bp.raw_source_total_sec}s → Cut: ${bp.achieved_timeline_sec}s •
        Audio: <code>${esc(assets.audio_bed ? assets.audio_bed.name : "Dialogue only")}</code> •
        LUT: <code>${esc(assets.lut ? assets.lut.name : "None linked")}</code>
      </small>
      <div class="pipe-grid">${stageHtml}</div>
    `;
  }

  if (Array.isArray(data.clips) && data.clips.length) {
    MEDIA_POOL = data.clips;
    renderMediaPool();
  }

  // Collapse floating dock cleanly to top-right pill so Ghost Cursor + FLIP choreography is 100% unobstructed!
  const dock = document.getElementById("floating-dock");
  const cBtn = document.getElementById("fd-collapse-btn");
  if (dock && !dock.classList.contains("collapsed")) {
    dock.classList.add("collapsed");
    if (cBtn) cBtn.textContent = "+";
  }

  // Reset timeline & visibly execute every autonomous action via the Ghost Cursor engine!
  CHOREO_RUN_ID += 1;
  const runId = CHOREO_RUN_ID;
  MONITOR_PLAYING = false;
  CHOREO_PAUSED = false;

  TIMELINE = {
    name: data.timeline_preview?.name || `Karya_Auto_${AUTO_TARGET_DURATION}s`,
    fps: 24,
    v1: [],
    v3_titles: [],
    markers: [],
  };
  SELECTED_CLIP_ID = null;
  UNDO_STACK = [];
  document.getElementById("activity-log").innerHTML = "";
  renderTimelineDOM();
  setPlayheadSec(0, true);

  CHOREO_QUEUE = data.plan?.actions || [];
  CHOREO_CURSOR = 0;
  CHOREO_RUNNING = true;
  document.getElementById("btn-pause-choreo").disabled = false;
  document.getElementById("btn-pause-choreo").textContent = "⏸ Pause";

  appendLog(
    `6-Stage Specialized Pipeline (${AUTO_TARGET_DURATION}s)`,
    stages.map((s) => `${s.stage_id}:${s.status}(${s.engine_used})`).join(" → ") || bp.rationale,
    "marker",
  );
  updateStepCounter();

  for (let i = 0; i < CHOREO_QUEUE.length; i++) {
    if (runId !== CHOREO_RUN_ID) return;
    await waitWhilePaused(runId);
    if (runId !== CHOREO_RUN_ID) return;

    CHOREO_CURSOR = i + 1;
    updateStepCounter();
    await executeAction(CHOREO_QUEUE[i]);
  }

  if (runId !== CHOREO_RUN_ID) return;
  CHOREO_RUNNING = false;
  document.getElementById("btn-pause-choreo").disabled = true;
  showGhostCursor(false);
  showMicroLabels(
    `✓ Autonomous ${AUTO_TARGET_DURATION}s Cut Complete (${CHOREO_QUEUE.length} visible edits) — Click '🚀 Open Resolve 21.1' or Export XML/OTIO`,
    0,
  );
  setPlayheadSec(0);
  setTimeout(hidePlayheadBadge, 3400);
}

async function handoffToResolve21() {
  if (!TIMELINE.v1.length) {
    alert("Timeline is empty — click '🤖 Auto-Decide & Watch Live' or '▶ Watch Auto-Edit Live' first.");
    return;
  }
  const res = await fetch("/api/resolve/handoff", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      timeline: TIMELINE,
      auto_launch: true,
      wait_timeout_sec: 0,
      lut_hint_path: LAST_AUTO_LUT_PATH,
    }),
  });
  const data = await res.json();
  if (!data.ok) {
    alert(data.error || "Resolve handoff failed.");
    return;
  }

  const exp = data.export;
  const ho = data.resolve_handoff;
  LAST_EXPORT_XML = exp.xml_preview || "";
  LAST_EXPORT_NAME = `${exp.sequence_name || "Karya_AutoEdit"}.xml`;

  const statusBadge = ho.ok
    ? `<span style="color:#34d399;font-weight:700;">CONNECTED &amp; ASSEMBLED IN RESOLVE STUDIO 21.1</span>`
    : `<span style="color:#f5a623;font-weight:700;">${esc(ho.status)} (Windows Resolve 21.1 not detected on this host)</span>`;

  document.getElementById("export-meta").innerHTML = `
    <strong>Resolve 21.1 Handoff Status:</strong> ${statusBadge}<br/>
    <strong>FCP7 XML:</strong> <code>${esc(exp.xml_path)}</code><br/>
    <strong>OTIO:</strong> ${esc(exp.otio?.ok ? exp.otio.path : (exp.otio?.error || "N/A"))}<br/>
    <strong>Next Steps:</strong><br/>${(ho.manual_instructions || []).map((line) => esc(line)).join("<br/>")}
  `;
  document.getElementById("export-xml-code").textContent = LAST_EXPORT_XML;
  document.getElementById("export-modal").classList.remove("hidden");
}

// ─── EDITABLE CREATIVE BRIEF & LEARNING VAULT (Sections 4, 5, 6, 7) ─────────
let ACTIVE_VAULT_BUCKET = "general_principles";
let LAST_BRIEF_DATA = null;

async function refreshVaultBadge() {
  try {
    const res = await fetch("/api/vault");
    const data = await res.json();
    const badge = document.getElementById("vault-count-badge");
    if (badge && data.ok) badge.textContent = `(${data.total_entries})`;
  } catch (e) {}
}

async function openCreativeBriefModal() {
  const mode = document.getElementById("brief-mode")?.value || "story_suspense";
  const behavior = document.getElementById("behavior-control")?.value || "suggest_improvements";
  const prompt = document.getElementById("story-prompt")?.value || "";

  const res = await fetch("/api/brief/generate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mode, behavior, prompt, clips: MEDIA_POOL }),
  });
  const data = await res.json();
  if (!data.ok) {
    alert(data.error || "Could not generate brief.");
    return;
  }
  const bf = data.editable_brief;
  LAST_BRIEF_DATA = bf;

  document.getElementById("bf-format").value = bf.inferred_format || "";
  document.getElementById("bf-platform").value = bf.intended_platform || "";
  document.getElementById("bf-subject").value = bf.main_subject || "";
  document.getElementById("bf-duration").value = bf.proposed_duration_sec || 60;
  document.getElementById("bf-emotion").value = bf.emotional_direction || "";
  document.getElementById("bf-pacing").value = bf.pacing || "";

  const clarifyEl = document.getElementById("brief-clarify-box");
  if (bf.clarifying_question) {
    const pills = (bf.clarifying_question.choices || [])
      .map((ch) => `<button class="btn-xs" onclick="pickBriefDirection('${esc(ch).replace(/'/g, "\\'")}')">${esc(ch)}</button>`)
      .join("");
    clarifyEl.innerHTML = `<strong>Focused Question:</strong> ${esc(bf.clarifying_question.question)}<div class="brief-choice-row">${pills}</div>`;
  } else {
    clarifyEl.innerHTML = `<strong>${esc(bf.mode_label)}</strong> • Behavior: <strong>${esc(bf.behavior_label)}</strong> — Edit any field below before running the pipeline.`;
  }

  const citEl = document.getElementById("bf-vault-citations");
  const hits = bf.influenced_by_vault_entries || [];
  if (hits.length) {
    citEl.innerHTML = `<strong>Influenced by Learning Vault (${hits.length}):</strong><br/>` + hits
      .map((h) => `• <em>[${esc(h.bucket.replace(/_/g, " "))}]</em> <strong>${esc(h.title)}</strong> — <small>${esc(h.citation)}</small>`)
      .join("<br/>");
  } else {
    citEl.innerHTML = `<strong>Learning Vault Citations:</strong> No entries added yet — click <em>📚 Learning Vault</em> to seed or add editing principles &amp; reference styles.`;
  }

  const uncEl = document.getElementById("bf-uncertainties");
  const uncs = bf.uncertainties || [];
  uncEl.innerHTML = uncs.length
    ? `<strong>Uncertainties &amp; Coverage Notes:</strong><br/>` + uncs.map((u) => `• ${esc(u)}`).join("<br/>")
    : `<strong>Uncertainties:</strong> None flagged — ready to run.`;

  document.getElementById("brief-modal").classList.remove("hidden");
}

function pickBriefDirection(choiceText) {
  const el = document.getElementById("bf-pacing");
  if (el) el.value = choiceText;
}

function closeBriefModal() {
  document.getElementById("brief-modal").classList.add("hidden");
}

async function approveBriefAndRun() {
  const dur = Number(document.getElementById("bf-duration")?.value || 60);
  selectAutoDuration(dur);
  if (LAST_BRIEF_DATA?.mapped_pipeline_mode) {
    const autoSel = document.getElementById("fd-auto-mode");
    if (autoSel) autoSel.value = LAST_BRIEF_DATA.mapped_pipeline_mode;
  }
  closeBriefModal();
  await runAutonomousDiscoveryLive();
}

async function openLearningVaultModal() {
  document.getElementById("vault-modal").classList.remove("hidden");
  await renderLearningVaultBucket();
}

function closeLearningVaultModal() {
  document.getElementById("vault-modal").classList.add("hidden");
}

async function selectVaultBucket(bucket) {
  ACTIVE_VAULT_BUCKET = bucket;
  document.querySelectorAll(".vtab").forEach((b) => {
    b.classList.toggle("active", b.dataset.bucket === bucket);
  });
  document.getElementById("vault-blend-bar")?.classList.toggle("hidden", bucket !== "editor_style_patterns");
  document.getElementById("vault-blend-result")?.classList.add("hidden");
  await renderLearningVaultBucket();
}

async function renderLearningVaultBucket() {
  const res = await fetch(`/api/vault?bucket=${encodeURIComponent(ACTIVE_VAULT_BUCKET)}`);
  const data = await res.json();
  await refreshVaultBadge();
  const list = document.getElementById("vault-entries-list");
  if (!list) return;
  const entries = data.entries || [];
  if (!entries.length) {
    list.innerHTML = `<div class="empty-hint">No entries in this bucket yet. Add one above or click <strong>✨ Starter Examples</strong>.</div>`;
    return;
  }
  const isStyle = ACTIVE_VAULT_BUCKET === "editor_style_patterns";
  list.innerHTML = entries.map((e) => `
    <div class="vault-card">
      <div style="display:flex;gap:8px;align-items:flex-start;flex:1;">
        ${isStyle ? `<input type="checkbox" class="blend-chk" value="${Number(e.id)}" style="margin-top:3px;" />` : ""}
        <div style="flex:1;">
          <div class="vault-card-title">${esc(e.title)}</div>
          <div class="vault-card-body">${esc(e.principle_text)}</div>
          <div class="vault-card-meta">Source: ${esc(e.source_label || e.source_type)} ${e.source_locator ? `• ${esc(e.source_locator)}` : ""} ${e.editor_name ? `• Editor: ${esc(e.editor_name)}` : ""}</div>
        </div>
      </div>
      <div style="display:flex;gap:4px;">
        ${e.bucket === "project_context" ? `<button class="btn-xs" onclick="promoteVaultEntry(${Number(e.id)})" title="Promote reusable rule into General Principles">⬆ Promote</button>` : ""}
        <button class="btn-xs" onclick="removeVaultEntry(${Number(e.id)})" title="Remove entry">✕</button>
      </div>
    </div>
  `).join("");
}

async function addVaultEntry() {
  const title = (document.getElementById("vault-new-title")?.value || "").trim();
  const source = (document.getElementById("vault-new-source")?.value || "").trim();
  const text = (document.getElementById("vault-new-text")?.value || "").trim();
  if (!title || !text) {
    alert("Enter both a title and a principle / observation.");
    return;
  }
  const res = await fetch("/api/vault/entry", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      bucket: ACTIVE_VAULT_BUCKET,
      title,
      principle_text: text,
      source_label: source || "User Entry",
      editor_name: ACTIVE_VAULT_BUCKET === "editor_style_patterns" ? (source || title) : "",
    }),
  });
  const data = await res.json();
  if (!data.ok) {
    alert(data.error || "Could not add entry.");
    return;
  }
  document.getElementById("vault-new-title").value = "";
  document.getElementById("vault-new-source").value = "";
  document.getElementById("vault-new-text").value = "";
  await renderLearningVaultBucket();
}

async function promoteVaultEntry(id) {
  await fetch("/api/vault/update", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ id, bucket: "general_principles" }),
  });
  await renderLearningVaultBucket();
}

async function removeVaultEntry(id) {
  await fetch("/api/vault/remove", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ id }),
  });
  await renderLearningVaultBucket();
}

async function seedVaultStarterExamples() {
  await fetch("/api/vault/seed-examples", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
  await renderLearningVaultBucket();
}

async function blendSelectedEditorStyles() {
  const ids = Array.from(document.querySelectorAll(".blend-chk:checked")).map((c) => Number(c.value));
  if (!ids.length) {
    alert("Check 2 or more reference editor style cards first.");
    return;
  }
  const res = await fetch("/api/vault/blend-styles", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ entry_ids: ids }),
  });
  const data = await res.json();
  const box = document.getElementById("vault-blend-result");
  if (!box) return;
  box.classList.remove("hidden");
  box.innerHTML = data.ok
    ? `<strong>Blended Style Preview:</strong> ${esc(data.preview_summary)}<br/><small>${esc(data.epistemic_note)}</small>`
    : `<strong>Error:</strong> ${esc(data.error || "Blend failed.")}`;
}

