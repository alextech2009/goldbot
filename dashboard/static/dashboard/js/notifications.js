(function () {
  const container = document.getElementById("toast-container");
  if (!container) return;

  const pollUrl = container.dataset.pollUrl;
  const soundEnabled = container.dataset.soundEnabled === "true";
  const desktopEnabled = container.dataset.desktopEnabled === "true";
  const storageKey = "goldbot_last_notification_id";
  const stored = localStorage.getItem(storageKey);
  let lastId = parseInt(stored || "0", 10);
  let baselineOnly = stored === null;

  if (desktopEnabled && "Notification" in window && Notification.permission === "default") {
    Notification.requestPermission();
  }

  function playSound() {
    if (!soundEnabled) return;
    try {
      const ctx = new (window.AudioContext || window.webkitAudioContext)();
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.frequency.value = 660;
      gain.gain.setValueAtTime(0.08, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.3);
      osc.start();
      osc.stop(ctx.currentTime + 0.3);
    } catch (err) {
      /* audio unavailable; skip silently */
    }
  }

  function showToast(event) {
    const toast = document.createElement("div");
    toast.className = "toast kind-" + event.kind;
    toast.textContent = event.message;
    container.appendChild(toast);
    setTimeout(() => toast.remove(), 8000);

    playSound();

    if (desktopEnabled && "Notification" in window && Notification.permission === "granted") {
      new Notification("GoldBot", { body: event.message });
    }
  }

  function poll() {
    fetch(pollUrl + "?since=" + lastId)
      .then((resp) => (resp.ok ? resp.json() : null))
      .then((data) => {
        if (!data) return;
        if (!baselineOnly) {
          data.events.forEach(showToast);
        }
        baselineOnly = false;
        if (data.last_id && data.last_id > lastId) {
          lastId = data.last_id;
          localStorage.setItem(storageKey, String(lastId));
        }
      })
      .catch(() => {
        /* transient network error; retry on next poll */
      });
  }

  poll();
  setInterval(poll, 5000);
})();
