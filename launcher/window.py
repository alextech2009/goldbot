"""FR-PKG-03: the launcher window — big Start bot/Stop bot/Open dashboard/
Settings/View logs buttons and a status light. A small self-contained HTML
page (no external assets, matches the dashboard's own dark theme) driven
by pywebview's bound JS API; LauncherController does all the real work, so
this file is just wiring.
"""

import threading
import time

import webview

from launcher.controller import LauncherController

POLL_INTERVAL_SECONDS = 2

_HTML = """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<style>
  body { background:#11131a; color:#e8e9ed; font-family:-apple-system,Segoe UI,sans-serif;
         margin:0; padding:28px; }
  h1 { font-size:1.1rem; color:#d9b44a; margin:0 0 18px; }
  .status { display:flex; align-items:center; gap:8px; margin-bottom:20px; font-size:0.95rem; }
  .dot { width:11px; height:11px; border-radius:50%; background:#9298a6; }
  .dot.running { background:#35c56a; }
  .dot.crashed { background:#e8605f; }
  button { display:block; width:100%; padding:12px; margin-bottom:10px; font-size:0.95rem;
           font-weight:600; border:none; border-radius:6px; cursor:pointer; }
  .btn-start { background:#35c56a; color:#11131a; }
  .btn-stop { background:#e8605f; color:#11131a; }
  .btn-secondary { background:#1b1e27; color:#e8e9ed; border:1px solid #272b36; }
  .btn-secondary:disabled, .btn-start:disabled, .btn-stop:disabled { opacity:0.4; cursor:default; }
</style>
</head>
<body>
  <h1>GoldBot Launcher</h1>
  <div class="status"><span id="dot" class="dot"></span><span id="status-text">Stopped</span></div>
  <button id="start-btn" class="btn-start" onclick="start()">Start bot</button>
  <button id="stop-btn" class="btn-stop" onclick="stop()" disabled>Stop bot</button>
  <button class="btn-secondary" onclick="pywebview.api.open_dashboard()">Open dashboard</button>
  <button class="btn-secondary" onclick="pywebview.api.open_settings()">Settings</button>
  <button class="btn-secondary" onclick="pywebview.api.view_logs()">View logs</button>
<script>
  function setButtons(running) {
    document.getElementById('start-btn').disabled = running;
    document.getElementById('stop-btn').disabled = !running;
  }
  function start() {
    setButtons(true);
    document.getElementById('status-text').textContent = 'Starting…';
    pywebview.api.start();
  }
  function stop() {
    pywebview.api.stop();
    setButtons(false);
    updateStatus('stopped');
  }
  function updateStatus(status) {
    const dot = document.getElementById('dot');
    const text = document.getElementById('status-text');
    dot.className = 'dot ' + status;
    setButtons(status === 'running');
    text.textContent = status === 'running' ? 'Running'
      : status === 'crashed' ? 'Bot stopped unexpectedly — click Start to restart'
      : 'Stopped';
  }
</script>
</body>
</html>"""


class LauncherAPI:
    """Bound as pywebview's js_api — every method here is callable from
    the page's JS as `pywebview.api.<name>()`.
    """

    def __init__(self, controller: LauncherController):
        self.controller = controller

    def start(self) -> bool:
        ready = self.controller.start()
        if ready:
            self.controller.open_dashboard()
        return ready

    def stop(self) -> None:
        self.controller.stop()

    def open_dashboard(self) -> None:
        self.controller.open_dashboard()

    def open_settings(self) -> None:
        self.controller.open_settings()

    def view_logs(self) -> None:
        self.controller.view_logs()


def _poll_status(window, controller: LauncherController) -> None:
    while True:
        try:
            window.evaluate_js(f"updateStatus('{controller.status()}')")
        except Exception:
            return  # window has closed
        time.sleep(POLL_INTERVAL_SECONDS)


def run(controller: LauncherController | None = None) -> None:
    controller = controller or LauncherController(auto_restart=False)
    api = LauncherAPI(controller)
    window = webview.create_window(
        "GoldBot Launcher", html=_HTML, js_api=api, width=380, height=360, resizable=False,
    )
    window.events.shown += lambda: threading.Thread(
        target=_poll_status, args=(window, controller), daemon=True,
    ).start()
    webview.start()


if __name__ == "__main__":
    run()
