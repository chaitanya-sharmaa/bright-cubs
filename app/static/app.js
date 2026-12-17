let activeEpisodeId = null;
let pollTimer = null;

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || `Request failed (${res.status})`);
  }
  return data;
}

function fmtDuration(sec) {
  if (!sec || sec <= 0) return "—";
  const m = Math.floor(sec / 60);
  const s = Math.round(sec % 60);
  return `${m}m ${String(s).padStart(2, "0")}s`;
}

function setupTabs() {
  document.querySelectorAll(".tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");
    });
  });
}

async function loadStatus() {
  const data = await api("/api/status");
  const s = data.settings;

  document.getElementById("headerChannelName").textContent = s.channel_name || "Bright Cubs Learning";
  document.getElementById("storiesCountBadge").textContent = `${data.recent_stories_count} unique stories created`;

  const schedPill = document.getElementById("schedulePill");
  if (s.daily_schedule_enabled && data.next_daily_run) {
    const dt = new Date(data.next_daily_run);
    schedPill.textContent = `Next Daily Run: ${dt.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })}`;
    schedPill.className = "pill pill-info";
  } else {
    schedPill.textContent = "Daily Schedule: Paused";
    schedPill.className = "pill pill-warn";
  }

  const yt = data.youtube;
  const ytPill = document.getElementById("ytPill");
  const ytBanner = document.getElementById("ytStatusBanner");
  if (yt.connected) {
    const name = yt.channel_title || "Connected Channel";
    ytPill.textContent = `YouTube: ${name}`;
    ytPill.className = "pill pill-ok";
    ytBanner.textContent = `Connected to YouTube channel: ${name}`;
    ytBanner.className = "status-banner ok";
  } else if (yt.has_client_secrets) {
    ytPill.textContent = "YouTube: Ready to Sign In";
    ytPill.className = "pill pill-warn";
    ytBanner.textContent = "OAuth client_secrets.json found! Click 'Connect YouTube Channel' to sign in.";
    ytBanner.className = "status-banner";
  } else {
    ytPill.textContent = "YouTube: Not Connected";
    ytPill.className = "pill pill-warn";
    ytBanner.textContent = "Paste your Google OAuth client_secrets.json below to enable automatic uploads.";
    ytBanner.className = "status-banner";
  }

  // Populate settings inputs
  document.getElementById("setChannelName").value = s.channel_name || "";
  document.getElementById("setGeminiKey").value = s.gemini_api_key || "";
  document.getElementById("setAnimationMode").value = s.animation_mode || "cartoon_2d";
  document.getElementById("setDuration").value = s.target_duration_minutes || 30;
  document.getElementById("setAgeGroup").value = s.age_group || "3-7 years";
  document.getElementById("setBgmVol").value = s.bgm_volume ?? 0.14;
  document.getElementById("setArtStyle").value = s.art_style || "";
  document.getElementById("setScheduleEnabled").checked = Boolean(s.daily_schedule_enabled);
  const hh = String(s.daily_schedule_hour ?? 8).padStart(2, "0");
  const mm = String(s.daily_schedule_minute ?? 0).padStart(2, "0");
  document.getElementById("setScheduleTime").value = `${hh}:${mm}`;
  document.getElementById("setAutoUpload").checked = Boolean(s.youtube_auto_upload);
  document.getElementById("setPrivacy").value = s.youtube_privacy || "private";

  document.getElementById("runMinutes").value = s.target_duration_minutes || 30;
  document.getElementById("runPrivacy").value = s.youtube_privacy || "private";
  document.getElementById("runAutoUpload").checked = Boolean(s.youtube_auto_upload);

  const voiceSel = document.getElementById("setVoice");
  voiceSel.innerHTML = "";
  (data.voices || []).forEach((v) => {
    const opt = document.createElement("option");
    opt.value = v.id;
    opt.textContent = v.label;
    if (v.id === s.voice) opt.selected = true;
    voiceSel.appendChild(opt);
  });

  setGeneratingButtons(data.pipeline_running);
}

function setGeneratingButtons(running) {
  document.getElementById("btnGenerate30").disabled = running;
  document.getElementById("btnGenerateTest").disabled = running;
}

async function loadEpisodes() {
  const episodes = await api("/api/episodes");
  const grid = document.getElementById("episodesGrid");

  const runningEp = episodes.find((e) => e.status === "running" || e.status === "queued");
  if (runningEp) {
    activeEpisodeId = runningEp.id;
    showProgress(runningEp);
    startPolling();
  }

  if (!episodes.length) {
    grid.innerHTML = `<div class="empty-state">No episodes generated yet. Click <strong>Quick 1-Min Preview Test</strong> or <strong>Generate Daily Episode</strong> above!</div>`;
    return;
  }

  grid.innerHTML = episodes
    .map((ep) => {
      const mediaHtml = ep.video_url_local
        ? `<video controls preload="metadata" poster="${ep.thumbnail_url_local || ""}" src="${ep.video_url_local}"></video>`
        : ep.thumbnail_url_local
        ? `<img src="${ep.thumbnail_url_local}" alt="Thumbnail" />`
        : `<div style="display:grid;place-items:center;height:100%;color:#ccc;font-size:13px;">${ep.current_step}</div>`;

      const chaptersHtml = (ep.chapters || [])
        .map((c) => `<div><strong>${c.timestamp}</strong> ${c.title}</div>`)
        .join("");

      let ytActionHtml = "";
      if (ep.youtube_url) {
        ytActionHtml = `
          <a class="btn btn-secondary" style="text-decoration:none" href="${ep.youtube_url}" target="_blank">Open on YouTube</a>
          ${
            ep.privacy_status !== "public"
              ? `<button class="btn btn-green" onclick="makePublic('${ep.id}')">Make Public</button>`
              : `<span class="pill pill-ok">Public</span>`
          }
        `;
      } else if (ep.status === "completed") {
        ytActionHtml = `
          <button class="btn btn-primary" onclick="uploadEpisode('${ep.id}', 'private')">Upload (Private)</button>
          <button class="btn btn-green" onclick="uploadEpisode('${ep.id}', 'public')">Upload (Public)</button>
        `;
      }

      return `
        <article class="ep-card">
          <div class="ep-media">${mediaHtml}</div>
          <div class="ep-body">
            <h3 class="ep-title">${ep.title}</h3>
            <div class="ep-meta">
              <span>Status: <strong>${ep.status}</strong></span>
              <span>Length: <strong>${fmtDuration(ep.actual_duration_sec)}</strong></span>
              <span>Target: ${ep.target_minutes}m</span>
            </div>
            ${ep.error_message ? `<div style="color:#b91c1c;font-size:12px;">${ep.error_message}</div>` : ""}
            ${chaptersHtml ? `<div class="ep-chapters">${chaptersHtml}</div>` : ""}
            <div class="ep-actions">${ytActionHtml}</div>
          </div>
        </article>
      `;
    })
    .join("");
}

function showProgress(ep) {
  const box = document.getElementById("liveProgressBox");
  box.classList.remove("hidden");
  document.getElementById("liveStepText").textContent = `${ep.title} — ${ep.current_step}`;
  document.getElementById("livePercent").textContent = `${ep.progress || 0}%`;
  document.getElementById("liveProgressBar").style.width = `${ep.progress || 0}%`;
}

function startPolling() {
  if (pollTimer) return;
  pollTimer = setInterval(async () => {
    try {
      const [status, episodes] = await Promise.all([api("/api/status"), api("/api/episodes")]);
      setGeneratingButtons(status.pipeline_running);

      if (activeEpisodeId) {
        const ep = episodes.find((e) => e.id === activeEpisodeId);
        if (ep) {
          showProgress(ep);
          const logs = await api(`/api/episodes/${activeEpisodeId}/logs`);
          const pre = document.getElementById("liveLogs");
          pre.textContent = logs.map((l) => `[${l.level.toUpperCase()}] ${l.message}`).join("\n");
          pre.scrollTop = pre.scrollHeight;

          if (!status.pipeline_running && ep.status !== "running") {
            clearInterval(pollTimer);
            pollTimer = null;
            await loadEpisodes();
            await loadStatus();
          }
        }
      }
    } catch (err) {
      console.error(err);
    }
  }, 2000);
}

async function triggerGenerate(overrideMinutes = null) {
  const target_minutes = overrideMinutes || Number(document.getElementById("runMinutes").value) || 30;
  const custom_theme = document.getElementById("customTheme").value.trim();
  const privacy_status = document.getElementById("runPrivacy").value;
  const auto_upload = document.getElementById("runAutoUpload").checked;

  try {
    setGeneratingButtons(true);
    const ep = await api("/api/episodes/generate", {
      method: "POST",
      body: JSON.stringify({ target_minutes, custom_theme, privacy_status, auto_upload }),
    });
    activeEpisodeId = ep.id;
    showProgress(ep);
    startPolling();
  } catch (err) {
    alert(err.message);
    setGeneratingButtons(false);
  }
}

window.uploadEpisode = async function (episodeId, privacy) {
  try {
    await api(`/api/episodes/${episodeId}/upload`, {
      method: "POST",
      body: JSON.stringify({ privacy_status: privacy }),
    });
    await loadEpisodes();
    alert(`Uploaded to YouTube as ${privacy}!`);
  } catch (err) {
    alert(`Upload error: ${err.message}`);
  }
};

window.makePublic = async function (episodeId) {
  try {
    await api(`/api/episodes/${episodeId}/privacy`, {
      method: "POST",
      body: JSON.stringify({ privacy_status: "public" }),
    });
    await loadEpisodes();
    alert("Video is now Public on YouTube!");
  } catch (err) {
    alert(err.message);
  }
};

document.addEventListener("DOMContentLoaded", async () => {
  setupTabs();
  await loadStatus();
  await loadEpisodes();

  document.getElementById("btnGenerate30").addEventListener("click", () => triggerGenerate(null));
  document.getElementById("btnGenerateTest").addEventListener("click", () => triggerGenerate(1));
  document.getElementById("btnRefreshEpisodes").addEventListener("click", loadEpisodes);

  document.getElementById("btnSaveSettings").addEventListener("click", async () => {
    const [hh, mm] = (document.getElementById("setScheduleTime").value || "08:00").split(":").map(Number);
    const payload = {
      channel_name: document.getElementById("setChannelName").value.trim() || "Bright Cubs Learning",
      gemini_api_key: document.getElementById("setGeminiKey").value.trim(),
      voice: document.getElementById("setVoice").value,
      animation_mode: document.getElementById("setAnimationMode").value,
      target_duration_minutes: Number(document.getElementById("setDuration").value) || 30,
      age_group: document.getElementById("setAgeGroup").value.trim() || "3-7 years",
      bgm_volume: Number(document.getElementById("setBgmVol").value) || 0.14,
      art_style: document.getElementById("setArtStyle").value.trim(),
      daily_schedule_enabled: document.getElementById("setScheduleEnabled").checked,
      daily_schedule_hour: hh || 0,
      daily_schedule_minute: mm || 0,
      youtube_auto_upload: document.getElementById("setAutoUpload").checked,
      youtube_privacy: document.getElementById("setPrivacy").value,
    };
    const msg = document.getElementById("settingsSavedMsg");
    try {
      await api("/api/settings", { method: "POST", body: JSON.stringify(payload) });
      msg.textContent = "Settings saved & schedule updated!";
      await loadStatus();
    } catch (err) {
      msg.textContent = `Error: ${err.message}`;
    }
  });

  document.getElementById("btnSaveSecrets").addEventListener("click", async () => {
    const msg = document.getElementById("ytActionMsg");
    try {
      await api("/api/youtube/secrets", {
        method: "POST",
        body: JSON.stringify({ json_content: document.getElementById("ytSecretsInput").value }),
      });
      msg.textContent = "Saved client_secrets.json! Now click 'Connect YouTube Channel'.";
      await loadStatus();
    } catch (err) {
      msg.textContent = `Error: ${err.message}`;
    }
  });

  document.getElementById("btnConnectYT").addEventListener("click", async () => {
    const msg = document.getElementById("ytActionMsg");
    msg.textContent = "Opening Google sign-in in your browser...";
    try {
      await api("/api/youtube/connect", { method: "POST" });
      msg.textContent = "YouTube channel connected!";
      await loadStatus();
    } catch (err) {
      msg.textContent = `Error: ${err.message}`;
    }
  });

  document.getElementById("btnDisconnectYT").addEventListener("click", async () => {
    await api("/api/youtube/disconnect", { method: "POST" });
    document.getElementById("ytActionMsg").textContent = "Disconnected YouTube channel.";
    await loadStatus();
  });
});
