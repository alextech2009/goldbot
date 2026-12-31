(function () {
  const scoreGauges = document.getElementById("score-gauges");
  const newsFeed = document.getElementById("news-feed");
  if (!scoreGauges || !newsFeed) return; // not on the News page

  const filterSymbol = document.getElementById("filter-symbol");
  const filterAffectsTrade = document.getElementById("filter-affects-trade");
  const filterMinImpact = document.getElementById("filter-min-impact");
  const seenHeadlineIds = new Set(
    Array.from(newsFeed.querySelectorAll(".news-card")).map((el) => el.dataset.id)
  );

  function canonicalFor(symbol) {
    if (symbol.toUpperCase().startsWith("XAUUSD")) return "XAUUSD";
    if (symbol.toUpperCase().startsWith("EURUSD")) return "EURUSD";
    return null;
  }

  function drawSpark(canvas, values) {
    const ctx = canvas.getContext("2d");
    const w = canvas.width, h = canvas.height;
    ctx.clearRect(0, 0, w, h);
    if (values.length < 2) return;
    ctx.beginPath();
    values.forEach((v, i) => {
      const x = (i / (values.length - 1)) * w;
      const y = h - ((v + 100) / 200) * h; // -100..100 mapped to the canvas height
      i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
    });
    const last = values[values.length - 1];
    ctx.strokeStyle = last >= 0
      ? getComputedStyle(document.documentElement).getPropertyValue("--green")
      : getComputedStyle(document.documentElement).getPropertyValue("--red");
    ctx.lineWidth = 1.5;
    ctx.stroke();
  }

  function updateGauges(scores) {
    scoreGauges.querySelectorAll("[data-symbol]").forEach((card) => {
      const canonical = canonicalFor(card.dataset.symbol);
      const data = canonical && scores[canonical];
      if (!data) return;
      card.querySelector('[data-field="score-value"]').textContent = data.current.toFixed(0);
      const marker = card.querySelector('[data-field="score-marker"]');
      marker.style.left = `${((data.current + 100) / 200) * 100}%`;
      drawSpark(card.querySelector('[data-field="score-spark"]'), data.history);
    });
  }

  function cardMatchesFilters(card) {
    const symbolFilter = filterSymbol.value;
    if (symbolFilter === "affects_xauusd" && card.dataset.affectsXauusd !== "1") return false;
    if (symbolFilter === "affects_eurusd" && card.dataset.affectsEurusd !== "1") return false;
    if (filterAffectsTrade.checked) {
      const effect = Array.from(card.classList).find((c) => c.startsWith("effect-"));
      if (effect === "effect-not_relevant") return false;
    }
    const minImpact = parseFloat(filterMinImpact.value || "0");
    if ((parseFloat(card.dataset.impact) || 0) < minImpact) return false;
    return true;
  }

  function applyFilters() {
    newsFeed.querySelectorAll(".news-card").forEach((card) => {
      card.style.display = cardMatchesFilters(card) ? "" : "none";
    });
  }

  [filterSymbol, filterAffectsTrade, filterMinImpact].forEach((el) => {
    el.addEventListener("input", applyFilters);
  });

  function effectClass(effect) {
    return `effect-${effect || "not_relevant"}`;
  }

  function renderCard(headline) {
    const el = document.createElement("div");
    el.className = `news-card ${effectClass(headline.trade_effect)} new-highlight`;
    el.dataset.id = headline.id;
    el.dataset.affectsXauusd = headline.affects_xauusd ? "1" : "0";
    el.dataset.affectsEurusd = headline.affects_eurusd ? "1" : "0";
    el.dataset.impact = headline.impact_score || 0;
    const confidence = (headline.confidence_pct || 0).toFixed(0);
    const impact = headline.impact_score || 0;
    el.innerHTML = `
      <div class="news-card-top">
        <span>${headline.source || ""} · ${headline.horizon || ""}</span>
        <span>Confidence ${confidence}%</span>
      </div>
      <div class="news-card-headline"></div>
      <div class="impact-bar-track"><div class="impact-bar-fill" style="width:${impact}%;"></div></div>
    `;
    el.querySelector(".news-card-headline").textContent = headline.headline;
    if (headline.web_search_summary) {
      const crossCheck = document.createElement("div");
      crossCheck.className = "text-muted";
      crossCheck.style.cssText = "font-size:0.78rem;margin-top:6px;border-top:1px solid rgba(255,255,255,0.08);padding-top:6px;";
      const strong = document.createElement("strong");
      strong.textContent = "Web-search cross-check: ";
      crossCheck.appendChild(strong);
      crossCheck.appendChild(document.createTextNode(headline.web_search_summary));
      (headline.web_search_sources || []).forEach((source, i) => {
        if (i === 0) crossCheck.appendChild(document.createElement("br"));
        const link = document.createElement("a");
        link.href = source.url;
        link.target = "_blank";
        link.rel = "noopener";
        link.textContent = source.title || source.url;
        crossCheck.appendChild(link);
        if (i < headline.web_search_sources.length - 1) crossCheck.appendChild(document.createTextNode(", "));
      });
      el.appendChild(crossCheck);
    }
    return el;
  }

  function updateHeadlines(headlines) {
    headlines.forEach((headline) => {
      if (seenHeadlineIds.has(String(headline.id))) return;
      seenHeadlineIds.add(String(headline.id));
      newsFeed.prepend(renderCard(headline));
    });
    applyFilters();
  }

  function updateCountdowns() {
    document.querySelectorAll("[data-countdown]").forEach((el) => {
      const target = new Date(el.dataset.countdown).getTime();
      const diffMs = target - Date.now();
      if (diffMs <= 0) {
        el.textContent = "happening now / past";
        return;
      }
      const hours = Math.floor(diffMs / 3600000);
      const minutes = Math.floor((diffMs % 3600000) / 60000);
      el.textContent = `in ${hours}h ${minutes}m`;
    });
  }
  updateCountdowns();
  setInterval(updateCountdowns, 60000);

  function connectSocket() {
    const protocol = location.protocol === "https:" ? "wss:" : "ws:";
    const socket = new WebSocket(`${protocol}//${location.host}/ws/news/`);
    socket.onmessage = (event) => {
      const snapshot = JSON.parse(event.data);
      updateGauges(snapshot.scores || {});
      updateHeadlines(snapshot.headlines || []);
    };
    socket.onclose = () => setTimeout(connectSocket, 2000);
  }

  connectSocket();
})();
