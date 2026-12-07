// Écran de montage : moniteur, frise (image et son), début, fin et passages retirés à la souris.
//
// Les temps « t » sont sur la piste de la vidéo (les fichiers gardés bout à bout, de 0 à total).
// Les temps « S » sont sur la frise entière : intro (0 → I), piste (I → I + total), outro.
// La lecture montre le résultat : les passages retirés sont sautés.
(function () {
  "use strict";

  var RULER = 26, V_TOP = 32, V_H = 62, A_TOP = V_TOP + V_H + 8, A_H = 54, HEIGHT = A_TOP + A_H + 12;
  var PAD = 14, HANDLE = 7, SNAP = 8, TILE_W = Math.round(V_H * 16 / 9);
  var MAX_PPS = 240;

  var root = document.querySelector("[data-montage]");
  var dataNode = document.getElementById("montage-data");
  if (!root || !dataNode) return;
  var data = JSON.parse(dataNode.textContent);
  var clips = data.clips;
  var T = data.total;
  var I = data.intro ? data.intro.duration : 0;
  var O = data.outro ? data.outro.duration : 0;
  var SEQ = I + T + O;
  var canEdit = data.can_edit;

  var $ = function (sel) { return root.querySelector(sel); };
  var scroller = $("[data-scroll]"), spacer = $("[data-spacer]"), canvas = $("[data-canvas]");
  var ctx = canvas.getContext("2d");
  var videoEl = $("[data-video]"), audioEl = $("[data-audio]"), musicEl = $("[data-music]");
  var bgImg = $("[data-bg-image]"), bgVideo = $("[data-bg-video]"), waveCanvas = $("[data-wave]");
  var logoEl = $("[data-logo]"), bannerEl = $("[data-banner]"), labelEl = $("[data-label]"), removedEl = $("[data-removed]");
  var zoomInput = $("[data-zoom]");
  var saveButton = document.querySelector("[data-save]");
  var saveState = document.querySelector("[data-save-state]");

  // Couleurs du thème (clair ou sombre), relues quand on change de thème.
  function color(name, fallback) { return window.kodeshColor ? window.kodeshColor(name, fallback) : fallback; }
  var C = {};
  function readColors() {
    C = {
      bg: color("--k-bg", "#e4e4e4"), card: color("--k-card", "#f5f5f5"), line: color("--k-line", "#d3d3d3"),
      muted: color("--k-muted", "#6a6a6a"), text: color("--k-text", "#1d1d1d"), neutral: color("--k-neutral-soft", "#dcdcdc"),
      accent: color("--k-accent", "#b45500"), accentSoft: color("--k-accent-soft", "#f8e4cc"),
      dark: color("--k-sidebar", "#ececec"), gold: color("--k-gold", "#e68619"), danger: color("--k-danger", "#c2261b"),
      sky: color("--k-sky", "#1473e6"),
    };
  }
  readColors();
  // « rgb(r, g, b) » → « rgba(r, g, b, a) » (les couleurs lues sur la page sont en rgb).
  function alpha(rgb, a) {
    var m = /rgba?\(([^)]+)\)/.exec(rgb || "");
    if (!m) return rgb;
    return "rgba(" + m[1].split(",").slice(0, 3).join(",") + "," + a + ")";
  }
  document.addEventListener("kodesh:theme", function () { readColors(); draw(); });

  // ---------- État du montage ----------
  var edit = { trimStart: data.trim_start || 0, trimEnd: data.trim_end, cuts: (data.cuts || []).map(copyCut) };
  var saved = JSON.stringify(edit);
  var past = [], future = [];
  var selection = null;      // {a, b} sur la piste
  var selectedCut = -1;
  var pos = I + edit.trimStart;  // tête de lecture (S)
  var pps = 1, hover = null, drag = null, playing = false, busy = false, segment = null;

  function copyCut(c) { return { start: +c.start, end: +c.end }; }
  function trimEnd() { return edit.trimEnd == null ? T : edit.trimEnd; }
  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }

  function normalizeCuts() {
    var list = edit.cuts.map(copyCut).map(function (c) {
      return { start: clamp(Math.min(c.start, c.end), 0, T), end: clamp(Math.max(c.start, c.end), 0, T) };
    }).filter(function (c) { return c.end - c.start >= 0.1; }).sort(function (a, b) { return a.start - b.start; });
    var merged = [];
    list.forEach(function (c) {
      var last = merged[merged.length - 1];
      if (last && c.start <= last.end) last.end = Math.max(last.end, c.end); else merged.push(c);
    });
    edit.cuts = merged;
  }

  function zones() {
    var z = [];
    if (edit.trimStart > 0) z.push({ start: 0, end: edit.trimStart, trim: true });
    edit.cuts.forEach(function (c) { z.push({ start: c.start, end: c.end }); });
    if (trimEnd() < T) z.push({ start: trimEnd(), end: T, trim: true });
    return z;
  }
  function isRemoved(t) { return zones().some(function (z) { return t >= z.start && t < z.end; }); }
  function nextKept(t) {
    var moved = true;
    while (moved) {
      moved = false;
      zones().forEach(function (z) { if (t >= z.start && t < z.end) { t = z.end; moved = true; } });
    }
    return t >= trimEnd() - 0.02 ? null : t;
  }
  function keptRanges() {
    var ranges = [], cursor = edit.trimStart, end = trimEnd();
    edit.cuts.forEach(function (c) {
      if (c.end <= cursor || c.start >= end) return;
      if (c.start > cursor) ranges.push([cursor, c.start]);
      cursor = Math.max(cursor, c.end);
    });
    if (end > cursor) ranges.push([cursor, end]);
    return ranges;
  }
  function keptLength() { return keptRanges().reduce(function (s, r) { return s + r[1] - r[0]; }, 0); }
  function keptBefore(t) {
    return keptRanges().reduce(function (s, r) { return s + Math.max(0, Math.min(r[1], t) - r[0]); }, 0);
  }
  function outputTime(S) {
    if (S < I) return S;
    if (S < I + T) return I + keptBefore(S - I);
    return I + keptLength() + (S - I - T);
  }

  function remember() {
    past.push(JSON.stringify(edit));
    if (past.length > 200) past.shift();
    future = [];
  }
  function restore(snapshot) { edit = JSON.parse(snapshot); selectedCut = -1; changed(); }
  function undo() { if (past.length) { future.push(JSON.stringify(edit)); restore(past.pop()); } }
  function redo() { if (future.length) { past.push(JSON.stringify(edit)); restore(future.pop()); } }

  // ---------- Temps ----------
  function fmt(seconds, precise) {
    seconds = Math.max(0, seconds || 0);
    var h = Math.floor(seconds / 3600), m = Math.floor((seconds % 3600) / 60), s = seconds % 60;
    var ss = precise ? s.toFixed(1).padStart(4, "0") : String(Math.floor(s)).padStart(2, "0");
    return h ? h + ":" + String(m).padStart(2, "0") + ":" + ss : m + ":" + ss;
  }

  // ---------- Moniteur et lecture ----------
  function clipAt(t) {
    for (var i = 0; i < clips.length; i++) {
      var c = clips[i];
      if (t < c.start + c.duration || i === clips.length - 1) return c;
    }
    return null;
  }
  function segmentAt(S) {
    if (data.intro && S < I) {
      return { kind: "intro", S0: 0, length: I, url: data.intro.url, video: true, name: "Intro", music: data.intro.music };
    }
    if (S >= I + T && data.outro) {
      return { kind: "outro", S0: I + T, length: O, url: data.outro.url, video: true, name: "Outro", music: data.outro.music };
    }
    var c = clipAt(Math.min(S - I, T - 0.001));
    return { kind: "clip", clip: c, S0: I + c.start, length: c.duration, url: c.url, video: c.video, name: c.name };
  }

  function waitFor(el, event) {
    return new Promise(function (resolve) {
      var done = function () { el.removeEventListener(event, done); resolve(); };
      el.addEventListener(event, done);
      setTimeout(done, 4000);
    });
  }

  function seek(S, keepPlaying) {
    S = clamp(S, 0, SEQ);
    pos = S;
    var seg = segmentAt(Math.min(S, SEQ - 0.001));
    var el = seg.video ? videoEl : audioEl;
    var other = seg.video ? audioEl : videoEl;
    other.pause();
    segment = seg;
    var local = clamp(S - seg.S0, 0, Math.max(0, seg.length - 0.01));
    busy = true;
    var ready = Promise.resolve();
    if (el.dataset.url !== seg.url) {
      el.dataset.url = seg.url;
      el.src = seg.url;
      ready = waitFor(el, "loadedmetadata");
    }
    // Intro ou outro avec un audio choisi dans le modèle : il remplace le son de la vidéo.
    videoEl.muted = Boolean(seg.music);
    if (seg.music) {
      if (musicEl.dataset.url !== seg.music.url) {
        musicEl.dataset.url = seg.music.url;
        musicEl.src = seg.music.url;
        ready = Promise.all([ready, waitFor(musicEl, "loadedmetadata")]);
      }
    } else {
      musicEl.pause();
    }
    showMonitor(seg);
    return ready.then(function () {
      try { el.currentTime = local; } catch (e) { /* métadonnées pas encore là */ }
      if (seg.music) {
        try { musicEl.currentTime = local; } catch (e) { /* idem */ }
        musicFade(local);
      }
      busy = false;
      if (keepPlaying && playing) {
        if (seg.music && local < (musicEl.duration || 0)) musicEl.play().catch(function () {});
        return el.play().catch(function () { setPlaying(false); });
      }
    }).then(draw);
  }

  function showMonitor(seg) {
    var background = seg.kind === "clip" && !seg.video;
    videoEl.hidden = background;
    if (data.background) {
      bgImg.hidden = !(background && data.background.type === "image");
      bgVideo.hidden = !(background && data.background.type === "video");
    }
    waveCanvas.hidden = !(background && data.waveform);
    if (logoEl.dataset.ready) logoEl.hidden = seg.kind !== "clip";
    labelEl.textContent = seg.name;
    if (background && data.background && data.background.type === "video") {
      if (playing) bgVideo.play().catch(function () {}); else bgVideo.pause();
    }
  }

  function updateOverlays() {
    var t = pos - I;
    var inTrack = pos >= I && pos < I + T;
    removedEl.hidden = !(inTrack && isRemoved(t));
    if (data.banner && inTrack && !isRemoved(t)) {
      var main = keptBefore(t);
      bannerEl.hidden = !(keptLength() >= 12 && main >= 5 && main <= 15);
    } else {
      bannerEl.hidden = true;
    }
  }

  // Fondu de fin de l'audio d'une intro ou d'une outro, comme au rendu.
  function musicFade(local) {
    if (!segment || !segment.music) return;
    var fade = Math.min(1, segment.length / 4);
    musicEl.volume = clamp((segment.length - local) / fade, 0, 1);
  }

  function activeElement() { return segment && segment.video ? videoEl : audioEl; }

  function setPlaying(value) {
    playing = value;
    var button = root.querySelector('[data-action="play"]');
    button.textContent = playing ? "❚❚" : "▶";
    button.setAttribute("aria-label", playing ? "Pause" : "Lecture");
    if (!playing) { videoEl.pause(); audioEl.pause(); musicEl.pause(); bgVideo.pause(); }
  }

  function play() {
    if (playing) { setPlaying(false); draw(); return; }
    startAudioGraph();
    if (pos >= SEQ - 0.05) pos = 0;
    if (pos >= I && pos < I + T && isRemoved(pos - I)) {
      var n = nextKept(pos - I);
      pos = n == null ? I + T : I + n;
    }
    setPlaying(true);
    seek(pos, true).then(function () { requestAnimationFrame(tick); });
  }

  function tick() {
    if (!playing) return;
    if (!busy && segment) {
      var el = activeElement();
      var S = segment.S0 + el.currentTime;
      pos = S;
      musicFade(el.currentTime);
      if (segment.kind === "clip") {
        var t = S - I;
        if (isRemoved(t)) {
          var n = nextKept(t);
          if (n == null) { if (data.outro) seek(I + T, true); else { setPlaying(false); } }
          else seek(I + n, true);
        } else if (el.ended || el.currentTime >= segment.length - 0.04) {
          var next = segment.S0 + segment.length;
          if (next >= I + trimEnd() - 0.02) { if (data.outro) seek(I + T, true); else setPlaying(false); }
          else seek(next, true);
        }
      } else if (el.ended || el.currentTime >= segment.length - 0.04) {
        if (segment.kind === "intro") {
          var first = nextKept(0);
          seek(first == null ? I + T : I + first, true);
        } else { setPlaying(false); pos = SEQ; }
      }
      followPlayhead();
      drawWave();
    }
    draw();
    requestAnimationFrame(tick);
  }

  // Forme d'onde animée sur le moniteur (vidéo d'audios), comme au rendu.
  var analyser = null, waveData = null;
  function startAudioGraph() {
    if (analyser || !data.waveform || !window.AudioContext) return;
    try {
      var audioCtx = new AudioContext();
      var source = audioCtx.createMediaElementSource(audioEl);
      analyser = audioCtx.createAnalyser();
      analyser.fftSize = 2048;
      source.connect(analyser);
      analyser.connect(audioCtx.destination);
      waveData = new Uint8Array(analyser.fftSize);
    } catch (e) { analyser = null; }
  }
  function drawWave() {
    if (!analyser || waveCanvas.hidden) return;
    var w = waveCanvas.getContext("2d");
    analyser.getByteTimeDomainData(waveData);
    w.clearRect(0, 0, waveCanvas.width, waveCanvas.height);
    w.strokeStyle = "rgba(255,255,255,.85)";
    w.lineWidth = 3;
    var mid = waveCanvas.height / 2;
    w.beginPath();
    for (var x = 0; x < waveCanvas.width; x += 3) {
      var v = (waveData[Math.floor(x / waveCanvas.width * waveData.length)] - 128) / 128;
      var h = Math.sqrt(Math.abs(v)) * mid;
      w.moveTo(x, mid - h); w.lineTo(x, mid + h);
    }
    w.stroke();
  }

  // ---------- Frise : géométrie ----------
  function width() { return scroller.clientWidth; }
  function xOf(S) { return PAD + S * pps - scroller.scrollLeft; }
  function sOf(x) { return (x + scroller.scrollLeft - PAD) / pps; }
  function fitPps() { return Math.max(0.0005, (width() - 2 * PAD) / Math.max(SEQ, 1)); }

  function setPps(value, anchorX) {
    var anchorS = sOf(anchorX);
    pps = clamp(value, fitPps(), MAX_PPS);
    spacer.style.width = Math.ceil(SEQ * pps + 2 * PAD) + "px";
    scroller.scrollLeft = anchorS * pps + PAD - anchorX;
    var min = fitPps(), ratio = Math.log(pps / min) / Math.log(MAX_PPS / min);
    zoomInput.value = String(Math.round(clamp(ratio, 0, 1) * 1000));
    draw();
  }
  function zoomBy(factor, anchorX) {
    setPps(pps * factor, anchorX == null ? clamp(xOf(pos), 0, width()) : anchorX);
  }

  function followPlayhead() {
    var x = xOf(pos);
    if (x > width() - 40 || x < 0) scroller.scrollLeft += x - width() * 0.25;
  }

  // ---------- Frise : dessin ----------
  var images = {};
  function image(url) {
    if (!url) return null;
    if (!images[url]) {
      var img = new Image();
      img.onload = draw;
      img.src = url;
      images[url] = img;
    }
    return images[url].complete && images[url].naturalWidth ? images[url] : null;
  }

  var hatch = null;
  function hatchPattern() {
    if (hatch) return hatch;
    var p = document.createElement("canvas");
    p.width = p.height = 10;
    var g = p.getContext("2d");
    g.fillStyle = "rgba(179,38,30,.28)";
    g.fillRect(0, 0, 10, 10);
    g.strokeStyle = "rgba(179,38,30,.75)";
    g.lineWidth = 2;
    g.beginPath(); g.moveTo(0, 10); g.lineTo(10, 0); g.stroke();
    hatch = ctx.createPattern(p, "repeat");
    return hatch;
  }

  function rulerStep() {
    var steps = [0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600];
    for (var i = 0; i < steps.length; i++) if (steps[i] * pps >= 80) return steps[i];
    return 7200;
  }

  function draw() {
    var w = width(), dpr = window.devicePixelRatio || 1;
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(HEIGHT * dpr)) {
      canvas.width = Math.round(w * dpr); canvas.height = Math.round(HEIGHT * dpr);
      canvas.style.width = w + "px"; canvas.style.height = HEIGHT + "px";
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, HEIGHT);
    ctx.fillStyle = C.card; ctx.fillRect(0, 0, w, HEIGHT);
    var s0 = sOf(0), s1 = sOf(w);

    // Règle
    ctx.fillStyle = C.bg; ctx.fillRect(0, 0, w, RULER);
    var step = rulerStep();
    ctx.font = "11px system-ui, sans-serif"; ctx.fillStyle = C.muted; ctx.strokeStyle = C.line;
    for (var s = Math.max(0, Math.floor(s0 / step) * step); s <= Math.min(SEQ, s1); s += step) {
      var x = Math.round(xOf(s)) + 0.5;
      ctx.beginPath(); ctx.moveTo(x, RULER - 8); ctx.lineTo(x, RULER); ctx.stroke();
      ctx.fillText(fmt(s), x + 3, 13);
      for (var k = 1; k < 5; k++) {
        var xs = Math.round(xOf(s + step * k / 5)) + 0.5;
        ctx.beginPath(); ctx.moveTo(xs, RULER - 4); ctx.lineTo(xs, RULER); ctx.stroke();
      }
    }

    // Intro et outro
    if (data.intro) bookend(0, I, "Intro " + data.intro.name, data.intro.music);
    if (data.outro) bookend(I + T, SEQ, "Outro " + data.outro.name, data.outro.music);

    // Fichiers : image et son
    clips.forEach(function (c, i) {
      var a = I + c.start, b = a + c.duration;
      if (b < s0 || a > s1) return;
      var xa = xOf(a), xb = xOf(b);
      ctx.save();
      ctx.beginPath(); ctx.rect(xa, V_TOP, xb - xa, V_H + 8 + A_H); ctx.clip();
      drawPicture(c, xa, xb);
      drawPeaks(c, xa, xb);
      ctx.fillStyle = "rgba(0,0,0,.66)";
      var label = (i + 1) + ". " + c.name;
      var lw = Math.min(ctx.measureText(label).width + 12, xb - xa);
      ctx.fillRect(Math.max(xa, 0), V_TOP, lw, 18);
      ctx.fillStyle = "#fff"; ctx.font = "600 11px system-ui, sans-serif";
      ctx.fillText(label, Math.max(xa, 0) + 6, V_TOP + 13);
      ctx.restore();
      ctx.fillStyle = C.card; ctx.fillRect(Math.round(xb) - 1, V_TOP, 2, V_H + 8 + A_H);
    });

    // Passages retirés, début et fin
    zones().forEach(function (z) {
      var xa = xOf(I + z.start), xb = xOf(I + z.end);
      if (xb < 0 || xa > w) return;
      ctx.fillStyle = z.trim ? "rgba(0,0,0,.6)" : hatchPattern();
      ctx.fillRect(xa, V_TOP, xb - xa, V_H + 8 + A_H);
    });
    edit.cuts.forEach(function (c, i) {
      var xa = xOf(I + c.start), xb = xOf(I + c.end);
      if (xb < 0 || xa > w) return;
      ctx.strokeStyle = C.danger; ctx.lineWidth = i === selectedCut ? 3 : 1.5;
      ctx.strokeRect(xa, V_TOP + 1, xb - xa, V_H + 6 + A_H);
      if (xb - xa > 26 && canEdit) {
        ctx.fillStyle = C.danger; ctx.beginPath(); ctx.arc(xb - 12, V_TOP + 12, 8, 0, Math.PI * 2); ctx.fill();
        ctx.strokeStyle = "#fff"; ctx.lineWidth = 2; ctx.beginPath();
        ctx.moveTo(xb - 15.5, V_TOP + 8.5); ctx.lineTo(xb - 8.5, V_TOP + 15.5);
        ctx.moveTo(xb - 8.5, V_TOP + 8.5); ctx.lineTo(xb - 15.5, V_TOP + 15.5); ctx.stroke();
      }
    });
    handle(I + edit.trimStart, "start");
    handle(I + trimEnd(), "end");

    // Sélection
    if (selection) {
      var sa = xOf(I + Math.min(selection.a, selection.b)), sb = xOf(I + Math.max(selection.a, selection.b));
      ctx.fillStyle = alpha(C.sky, .22); ctx.fillRect(sa, RULER, sb - sa, HEIGHT - RULER);
      ctx.strokeStyle = C.sky; ctx.lineWidth = 2; ctx.strokeRect(sa, RULER + 1, sb - sa, HEIGHT - RULER - 2);
      ctx.fillStyle = C.sky; ctx.fillRect(sa, RULER, sb - sa, 4);
    }

    // Survol
    if (hover != null && !drag) {
      var hx = Math.round(xOf(hover)) + 0.5;
      ctx.strokeStyle = C.muted; ctx.setLineDash([3, 3]); ctx.lineWidth = 1;
      ctx.beginPath(); ctx.moveTo(hx, RULER); ctx.lineTo(hx, HEIGHT); ctx.stroke(); ctx.setLineDash([]);
    }

    // Tête de lecture
    var px = Math.round(xOf(pos)) + 0.5;
    ctx.strokeStyle = C.danger; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.moveTo(px, RULER - 2); ctx.lineTo(px, HEIGHT); ctx.stroke();
    ctx.fillStyle = C.danger; ctx.beginPath();
    ctx.moveTo(px - 6, 4); ctx.lineTo(px + 6, 4); ctx.lineTo(px + 6, 14); ctx.lineTo(px, 21); ctx.lineTo(px - 6, 14);
    ctx.closePath(); ctx.fill();

    updateReadouts();
  }

  function bookend(a, b, label, music) {
    var xa = xOf(a), xb = xOf(b);
    ctx.fillStyle = C.neutral; ctx.fillRect(xa, V_TOP, xb - xa, V_H);
    ctx.fillStyle = music ? C.gold : C.bg; ctx.fillRect(xa, A_TOP, xb - xa, A_H);
    ctx.save(); ctx.beginPath(); ctx.rect(xa, V_TOP, xb - xa, V_H + 8 + A_H); ctx.clip();
    ctx.fillStyle = C.muted; ctx.font = "600 11px system-ui, sans-serif"; ctx.fillText(label, xa + 6, V_TOP + 16);
    ctx.fillStyle = music ? "#1d1d1d" : C.muted;
    ctx.fillText(music ? "♪ " + music.name : "Son de la vidéo", xa + 6, A_TOP + A_H / 2 + 4);
    ctx.restore();
    ctx.fillStyle = C.card; ctx.fillRect(Math.round(xb) - 1, V_TOP, 2, V_H + 8 + A_H);
  }

  function drawPicture(c, xa, xb) {
    var w = width();
    var strip = c.video ? image(c.filmstrip) : null;
    var bg = !c.video && data.background && data.background.type === "image" ? image(data.background.url) : null;
    ctx.fillStyle = "#141414"; // piste image : toujours sombre, comme une vidéo
    ctx.fillRect(xa, V_TOP, xb - xa, V_H);
    if (!strip && !bg) {
      if (!c.video) {
        ctx.fillStyle = "rgba(255,255,255,.55)"; ctx.font = "11px system-ui, sans-serif";
        ctx.fillText(data.background ? "Fond vidéo du modèle" : "Fond uni", Math.max(xa, 0) + 6, V_TOP + V_H - 10);
      }
      return;
    }
    var first = Math.max(0, Math.floor((0 - xa) / TILE_W)), last = Math.ceil((Math.min(xb, w) - xa) / TILE_W);
    for (var j = first; j < last; j++) {
      var x = xa + j * TILE_W;
      if (strip) {
        var t = clamp((j + 0.5) * TILE_W / pps, 0, c.duration);
        var frame = clamp(Math.floor(t / c.duration * c.frames), 0, c.frames - 1);
        ctx.drawImage(strip, frame * 160, 0, 160, 90, x, V_TOP, TILE_W, V_H);
      } else {
        ctx.drawImage(bg, x, V_TOP, TILE_W, V_H);
      }
    }
  }

  function drawPeaks(c, xa, xb) {
    ctx.fillStyle = C.accentSoft; ctx.fillRect(xa, A_TOP, xb - xa, A_H);
    var peaks = c.peaks;
    if (!peaks || !peaks.length) return;
    var mid = A_TOP + A_H / 2, from = Math.max(0, Math.floor(xa)), to = Math.min(width(), Math.ceil(xb));
    ctx.fillStyle = C.accent;
    for (var x = from; x < to; x += 2) {
      var t0 = sOf(x) - I - c.start, t1 = sOf(x + 2) - I - c.start;
      var i0 = clamp(Math.floor(t0 / c.duration * peaks.length), 0, peaks.length - 1);
      var i1 = clamp(Math.ceil(t1 / c.duration * peaks.length), i0 + 1, peaks.length);
      var peak = 0;
      for (var i = i0; i < i1; i++) peak = Math.max(peak, peaks[i]);
      var h = Math.max(1, peak * (A_H / 2 - 4));
      ctx.fillRect(x, mid - h, 1.5, h * 2);
    }
  }

  function handle(S, side) {
    var x = xOf(S);
    if (x < -10 || x > width() + 10) return;
    ctx.fillStyle = C.gold;
    var hx = side === "start" ? x : x - HANDLE;
    ctx.fillRect(hx, V_TOP - 4, HANDLE, V_H + 8 + A_H + 4);
    ctx.fillStyle = "rgba(0,0,0,.65)";
    for (var k = 0; k < 3; k++) ctx.fillRect(hx + 2, V_TOP + V_H / 2 - 6 + k * 5, HANDLE - 4, 2);
  }

  // ---------- Affichages ----------
  function updateReadouts() {
    var total = I + keptLength() + O;
    $("[data-time]").textContent = fmt(outputTime(pos), true);
    $("[data-duration]").textContent = fmt(total);
    var seg = segmentAt(Math.min(pos, SEQ - 0.001));
    $("[data-where]").textContent = seg.kind === "clip"
      ? " · " + seg.name + " à " + fmt(pos - seg.S0, true) : " · " + seg.name;
    document.querySelector("[data-final-duration]").textContent = fmt(total);
    var n = edit.cuts.length;
    document.querySelector("[data-cut-count]").textContent = n ? n + " passage" + (n > 1 ? "s" : "") + " retiré" + (n > 1 ? "s" : "") : "";
    updateOverlays();
    var dirty = JSON.stringify(edit) !== saved;
    if (saveButton) saveButton.disabled = !dirty;
    if (saveState && !saveState.dataset.busy) saveState.textContent = dirty ? "Modifications non enregistrées" : "";
    setDisabled("cut", !selection || !canEdit);
    setDisabled("keep", !selection || !canEdit);
    setDisabled("undo", !past.length);
    setDisabled("redo", !future.length);
  }
  function setDisabled(action, value) {
    var b = root.querySelector('[data-action="' + action + '"]');
    if (b) b.disabled = value;
  }

  function changed() {
    normalizeCuts();
    renderCutList();
    draw();
  }

  function renderCutList() {
    var list = $("[data-cut-list]");
    list.innerHTML = "";
    var items = [];
    if (edit.trimStart > 0) items.push({ label: "Avant " + fmt(edit.trimStart) + " (début du film)", at: edit.trimStart, kind: "start" });
    edit.cuts.forEach(function (c, i) {
      items.push({ label: fmt(c.start) + " → " + fmt(c.end) + " · " + fmt(c.end - c.start), at: c.start, kind: "cut", index: i });
    });
    if (trimEnd() < T) items.push({ label: "Après " + fmt(trimEnd()) + " (fin du film)", at: trimEnd(), kind: "end" });
    if (!items.length) {
      var empty = document.createElement("li");
      empty.className = "muted small";
      empty.textContent = "Rien n'est retiré : toute la piste est gardée.";
      list.appendChild(empty);
      return;
    }
    items.forEach(function (item) {
      var li = document.createElement("li");
      if (item.kind === "cut" && item.index === selectedCut) li.className = "is-selected";
      var go = document.createElement("button");
      go.type = "button"; go.className = "link"; go.textContent = item.label;
      go.addEventListener("click", function () {
        if (item.kind === "cut") selectedCut = item.index;
        seek(I + Math.max(0, item.at - 2), playing);
        reveal(I + item.at);
        renderCutList(); draw();
      });
      li.appendChild(go);
      if (canEdit) {
        var undoIt = document.createElement("button");
        undoIt.type = "button"; undoIt.className = "secondary small"; undoIt.textContent = "Rétablir";
        undoIt.addEventListener("click", function () {
          remember();
          if (item.kind === "start") edit.trimStart = 0;
          else if (item.kind === "end") edit.trimEnd = null;
          else edit.cuts.splice(item.index, 1);
          selectedCut = -1;
          changed();
        });
        li.appendChild(undoIt);
      }
      list.appendChild(li);
    });
  }

  function reveal(S) {
    var x = xOf(S);
    if (x < 30 || x > width() - 30) scroller.scrollLeft += x - width() / 2;
  }

  // ---------- Souris ----------
  function point(event) {
    var r = canvas.getBoundingClientRect();
    return { x: event.clientX - r.left, y: event.clientY - r.top };
  }
  function hit(p) {
    if (p.y < RULER) return { type: "ruler" };
    if (!canEdit) return { type: "track" };
    var near = function (S) { return Math.abs(p.x - xOf(S)) <= HANDLE; };
    for (var i = 0; i < edit.cuts.length; i++) {
      var c = edit.cuts[i], xa = xOf(I + c.start), xb = xOf(I + c.end);
      if (xb - xa > 26 && Math.hypot(p.x - (xb - 12), p.y - (V_TOP + 12)) <= 9) return { type: "cut-remove", index: i };
    }
    if (near(I + edit.trimStart)) return { type: "trim-start" };
    if (near(I + trimEnd())) return { type: "trim-end" };
    for (var j = 0; j < edit.cuts.length; j++) {
      if (near(I + edit.cuts[j].start)) return { type: "cut-start", index: j };
      if (near(I + edit.cuts[j].end)) return { type: "cut-end", index: j };
    }
    var t = sOf(p.x) - I;
    for (var k = 0; k < edit.cuts.length; k++) {
      if (t >= edit.cuts[k].start && t <= edit.cuts[k].end) return { type: "cut", index: k };
    }
    return { type: "track" };
  }

  // Aimante un temps vers les repères proches (sans l'élément qu'on est en train de tirer).
  function snap(S, h) {
    var type = h ? h.type : "track", own = /^cut-/.test(type) ? h.index : -1;
    var targets = [I, I + T];
    if (type === "track") targets.push(pos);
    if (type !== "trim-start") targets.push(I + edit.trimStart);
    if (type !== "trim-end") targets.push(I + trimEnd());
    clips.forEach(function (c) { targets.push(I + c.start); });
    edit.cuts.forEach(function (c, i) { if (i !== own) { targets.push(I + c.start, I + c.end); } });
    var best = S, dist = SNAP / pps;
    targets.forEach(function (target) { if (Math.abs(target - S) < dist) { dist = Math.abs(target - S); best = target; } });
    return best;
  }

  canvas.addEventListener("mousedown", function (event) {
    if (event.button !== 0) return;
    event.preventDefault();
    scroller.focus({ preventScroll: true });
    var p = point(event), h = hit(p);
    if (h.type === "cut-remove") {
      remember(); edit.cuts.splice(h.index, 1); selectedCut = -1; changed(); return;
    }
    if (h.type === "cut") { selectedCut = h.index; renderCutList(); draw(); return; }
    drag = { hit: h, x0: p.x, moved: false, before: JSON.stringify(edit) };
    if (h.type === "ruler") { drag.scrub = true; seek(sOf(p.x), playing); }
  });

  window.addEventListener("mousemove", function (event) {
    var p = point(event);
    if (!drag) {
      if (event.target === canvas) {
        hover = clamp(sOf(p.x), 0, SEQ);
        var h = hit(p);
        canvas.style.cursor = /trim|cut-start|cut-end/.test(h.type) ? "ew-resize"
          : h.type === "cut-remove" || h.type === "cut" ? "pointer" : h.type === "ruler" ? "col-resize" : "crosshair";
        draw();
      }
      return;
    }
    if (Math.abs(p.x - drag.x0) > 3) drag.moved = true;
    if (!drag.moved) return;
    var S = clamp(sOf(p.x), 0, SEQ), t = clamp(snap(S, drag.hit) - I, 0, T);
    var h = drag.hit;
    if (drag.scrub) { seek(S, false); return; }
    if (h.type === "trim-start") edit.trimStart = clamp(t, 0, trimEnd() - 1);
    else if (h.type === "trim-end") edit.trimEnd = clamp(t, edit.trimStart + 1, T) >= T - 0.05 ? null : clamp(t, edit.trimStart + 1, T);
    else if (h.type === "cut-start") edit.cuts[h.index].start = Math.min(t, edit.cuts[h.index].end - 0.1);
    else if (h.type === "cut-end") edit.cuts[h.index].end = Math.max(t, edit.cuts[h.index].start + 0.1);
    else if (canEdit) {
      var a = clamp(snap(drag.x0Time != null ? drag.x0Time : (drag.x0Time = sOf(drag.x0)), h) - I, 0, T);
      selection = { a: a, b: t };
      selectedCut = -1;
    } else { seek(S, false); return; }
    if (h.type !== "track") { pos = I + t; if (!playing) seek(pos, false); }
    draw();
  });

  window.addEventListener("mouseup", function (event) {
    if (!drag) return;
    var d = drag;
    drag = null;
    if (!d.moved && !d.scrub) {
      selection = null;
      seek(clamp(sOf(point(event).x), 0, SEQ), playing);
    } else if (d.hit.type !== "track" && d.hit.type !== "ruler" && JSON.stringify(edit) !== d.before) {
      past.push(d.before); future = [];
      changed();
    } else if (selection && Math.abs(selection.a - selection.b) < 0.1) {
      selection = null;
    }
    draw();
  });

  canvas.addEventListener("mouseleave", function () { hover = null; draw(); });
  scroller.addEventListener("scroll", draw);
  scroller.addEventListener("wheel", function (event) {
    if (event.ctrlKey || event.metaKey) {
      event.preventDefault();
      zoomBy(event.deltaY < 0 ? 1.25 : 0.8, point(event).x);
    } else if (Math.abs(event.deltaY) > Math.abs(event.deltaX)) {
      event.preventDefault();
      scroller.scrollLeft += event.deltaY;
    }
  }, { passive: false });
  zoomInput.addEventListener("input", function () {
    var min = fitPps();
    setPps(min * Math.pow(MAX_PPS / min, zoomInput.value / 1000), clamp(xOf(pos), 0, width()));
  });
  window.addEventListener("resize", function () { setPps(pps, clamp(xOf(pos), 0, width())); });

  // ---------- Actions ----------
  function cutSelection() {
    if (!selection) return;
    var a = Math.min(selection.a, selection.b), b = Math.max(selection.a, selection.b);
    if (b - a < 0.1) return;
    remember();
    edit.cuts.push({ start: a, end: b });
    selection = null;
    changed();
  }
  function keepSelection() {
    if (!selection) return;
    remember();
    var a = Math.min(selection.a, selection.b), b = Math.max(selection.a, selection.b);
    edit.trimStart = a;
    edit.trimEnd = b >= T - 0.05 ? null : b;
    selection = null;
    changed();
  }
  function trackTime() { return clamp(pos - I, 0, T); }
  function mark(which) {
    var t = trackTime();
    if (!selection) selection = { a: t, b: t };
    if (which === "in") selection.a = t; else selection.b = t;
    selectedCut = -1;
    draw();
  }
  function setTrim(which) {
    var t = trackTime();
    remember();
    if (which === "start") {
      if (t >= trimEnd() - 1) { past.pop(); return flash("Le début doit rester avant la fin."); }
      edit.trimStart = t;
    } else {
      if (t <= edit.trimStart + 1) { past.pop(); return flash("La fin doit rester après le début."); }
      edit.trimEnd = t >= T - 0.05 ? null : t;
    }
    changed();
  }
  function flash(message) {
    if (!saveState) return;
    saveState.textContent = message;
    saveState.dataset.busy = "1";
    setTimeout(function () { delete saveState.dataset.busy; draw(); }, 2500);
  }

  var actions = {
    play: play,
    start: function () { seek(0, playing); reveal(0); },
    end: function () { seek(SEQ - 0.05, false); reveal(SEQ); },
    back: function () { seek(pos - 5, playing); reveal(pos); },
    forward: function () { seek(pos + 5, playing); reveal(pos); },
    "trim-start": function () { setTrim("start"); },
    "trim-end": function () { setTrim("end"); },
    "mark-in": function () { mark("in"); },
    "mark-out": function () { mark("out"); },
    cut: cutSelection,
    keep: keepSelection,
    undo: undo,
    redo: redo,
    "zoom-in": function () { zoomBy(1.6); },
    "zoom-out": function () { zoomBy(1 / 1.6); },
    "zoom-fit": function () { setPps(fitPps(), 0); scroller.scrollLeft = 0; draw(); },
  };
  root.addEventListener("click", function (event) {
    var button = event.target.closest("[data-action]");
    if (!button || !actions[button.dataset.action]) return;
    actions[button.dataset.action]();
    if (event.detail) button.blur();  // clic souris : Espace ne doit pas « recliquer » le bouton
  });

  document.addEventListener("keydown", function (event) {
    if (event.target.closest("input, textarea, select")) return;
    var key = event.key, mod = event.ctrlKey || event.metaKey;
    var handled = true;
    if (key === " ") play();
    else if (key === "ArrowLeft" || key === "ArrowRight") {
      var step = event.shiftKey ? 30 : event.altKey ? 1 / 30 : 5;
      seek(pos + (key === "ArrowLeft" ? -step : step), playing); reveal(pos);
    } else if (mod && (key === "z" || key === "Z")) { if (event.shiftKey) redo(); else undo(); }
    else if (mod && (key === "y" || key === "Y")) redo();
    else if (mod) handled = false;
    else if (key === "Home") actions.start();
    else if (key === "End") actions.end();
    else if (!canEdit && /^[iIoOxX\[\]]$|Delete|Backspace/.test(key)) handled = false;
    else if (key === "i" || key === "I") mark("in");
    else if (key === "o" || key === "O") mark("out");
    else if (key === "[") setTrim("start");
    else if (key === "]") setTrim("end");
    else if (key === "x" || key === "X" || key === "Delete" || key === "Backspace") {
      if (selection) cutSelection();
      else if (selectedCut >= 0) { remember(); edit.cuts.splice(selectedCut, 1); selectedCut = -1; changed(); }
    } else if (key === "Escape") { selection = null; selectedCut = -1; renderCutList(); draw(); }
    else if (key === "+" || key === "=") zoomBy(1.6);
    else if (key === "-") zoomBy(1 / 1.6);
    else handled = false;
    if (handled) event.preventDefault();
  });

  // ---------- Enregistrement ----------
  function save() {
    if (!saveButton) return;
    saveButton.disabled = true;
    saveState.dataset.busy = "1";
    saveState.textContent = "Enregistrement…";
    fetch(data.save_url, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRFToken": root.dataset.csrf },
      body: JSON.stringify({ trim_start: edit.trimStart, trim_end: edit.trimEnd, cuts: edit.cuts }),
      credentials: "same-origin",
    }).then(function (response) {
      return response.json().then(function (body) { return { ok: response.ok, body: body }; });
    }).then(function (result) {
      delete saveState.dataset.busy;
      if (!result.ok) { saveState.textContent = result.body.error || "Enregistrement impossible."; draw(); return; }
      edit = { trimStart: result.body.trim_start, trimEnd: result.body.trim_end, cuts: result.body.cuts.map(copyCut) };
      saved = JSON.stringify(edit);
      changed();
      saveState.textContent = data.rendered ? "Enregistré. Relancez le rendu pour l'appliquer." : "Enregistré.";
      saveState.dataset.busy = "1";
      setTimeout(function () { delete saveState.dataset.busy; }, 4000);
    }).catch(function () {
      delete saveState.dataset.busy;
      saveState.textContent = "Enregistrement impossible (connexion ?).";
      draw();
    });
  }
  if (saveButton) saveButton.addEventListener("click", save);
  document.addEventListener("keydown", function (event) {
    if ((event.ctrlKey || event.metaKey) && (event.key === "s" || event.key === "S")) { event.preventDefault(); save(); }
  });
  window.addEventListener("beforeunload", function (event) {
    if (JSON.stringify(edit) !== saved) { event.preventDefault(); event.returnValue = ""; }
  });

  // ---------- Démarrage ----------
  if (data.background) {
    if (data.background.type === "image") bgImg.src = data.background.url;
    else bgVideo.src = data.background.url;
  }
  if (data.logo) {
    logoEl.src = data.logo.url;
    logoEl.className = "monitor-logo logo-" + data.logo.position;
    logoEl.dataset.ready = "1";
  }
  if (data.banner) {
    bannerEl.querySelector("strong").textContent = data.banner.name;
    bannerEl.querySelector("span").textContent = data.banner.role || "";
  }
  normalizeCuts();
  renderCutList();
  setPps(fitPps(), 0);
  seek(pos, false);
})();
