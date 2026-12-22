(function () {
  const TIMEFRAME_SECONDS = { M1: 60, M5: 300, M15: 900, H1: 3600, H4: 14400 };
  const STALE_AFTER_MS = 10000;

  const tickerBar = document.getElementById("ticker-bar");
  const chartContainer = document.getElementById("price-chart");
  if (!tickerBar || !chartContainer) return; // not on the Overview page

  const priceHistory = {}; // symbol -> array of recent bid prices, for sparklines
  let lastMessageAt = 0;
  let currentSymbol = document.getElementById("chart-symbol").value;
  let currentTimeframe = "M15";
  let lastCandle = null;
  let candleSeries = null;

  function decimalsFor(price) {
    return price >= 100 ? 2 : 5;
  }

  function flash(el, direction) {
    el.classList.remove("flash-up", "flash-down");
    void el.offsetWidth; // restart animation
    el.classList.add(direction > 0 ? "flash-up" : "flash-down");
  }

  function setNumber(el, value, decimals) {
    const previous = parseFloat(el.dataset.value || "NaN");
    const text = value.toFixed(decimals);
    el.textContent = text;
    el.dataset.value = String(value);
    if (!Number.isNaN(previous) && value !== previous) {
      flash(el, value > previous ? 1 : -1);
    }
  }

  function drawSparkline(canvas, prices) {
    const ctx = canvas.getContext("2d");
    const w = canvas.width, h = canvas.height;
    ctx.clearRect(0, 0, w, h);
    if (prices.length < 2) return;
    const min = Math.min(...prices), max = Math.max(...prices);
    const range = max - min || 1;
    ctx.beginPath();
    prices.forEach((p, i) => {
      const x = (i / (prices.length - 1)) * w;
      const y = h - ((p - min) / range) * h;
      i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y);
    });
    const up = prices[prices.length - 1] >= prices[0];
    ctx.strokeStyle = up
      ? getComputedStyle(document.documentElement).getPropertyValue("--green")
      : getComputedStyle(document.documentElement).getPropertyValue("--red");
    ctx.lineWidth = 1.5;
    ctx.stroke();
  }

  function updateTicker(symbol, tick) {
    const item = tickerBar.querySelector(`[data-symbol="${symbol}"]`);
    if (!item) return;
    const decimals = decimalsFor(tick.bid);

    setNumber(item.querySelector('[data-field="price"]'), tick.bid, decimals);

    if (!priceHistory[symbol]) priceHistory[symbol] = [];
    const history = priceHistory[symbol];
    history.push(tick.bid);
    if (history.length > 60) history.shift();

    const changeEl = item.querySelector('[data-field="change"]');
    const change = history.length > 1 ? tick.bid - history[0] : 0;
    changeEl.textContent = (change >= 0 ? "+" : "") + change.toFixed(decimals) + " today";
    changeEl.className = "ticker-change " + (change >= 0 ? "text-green" : "text-red");

    drawSparkline(item.querySelector('[data-field="spark"]'), history);
  }

  function setConnectionHealth(snapshot) {
    const mt5Dot = document.getElementById("dot-mt5");
    const botDot = document.getElementById("dot-bot");
    document.getElementById("status-mt5").textContent = snapshot.mt5_connected ? "Connected" : "Disconnected";
    mt5Dot.className = "dot " + (snapshot.mt5_connected ? "online" : "offline");
    document.getElementById("status-bot").textContent = snapshot.bot_online ? "Running" : "Offline";
    botDot.className = "dot " + (snapshot.bot_online ? "online" : "offline");

    const reconnectBanner = document.getElementById("reconnect-banner");
    if (reconnectBanner) {
      if (!snapshot.mt5_connected && snapshot.heartbeat_detail) {
        reconnectBanner.textContent = snapshot.heartbeat_detail;
        reconnectBanner.style.display = "";
      } else {
        reconnectBanner.style.display = "none";
      }
    }

    if (snapshot.account) {
      const decimals = 2;
      setNumber(document.getElementById("account-balance"), snapshot.account.balance, decimals);
      setNumber(document.getElementById("account-equity"), snapshot.account.equity, decimals);
    }
  }

  function checkStale() {
    const banner = document.getElementById("stale-banner");
    const stale = lastMessageAt && Date.now() - lastMessageAt > STALE_AFTER_MS;
    banner.style.display = stale ? "block" : "none";
  }
  setInterval(checkStale, 2000);

  function connectSocket() {
    const protocol = location.protocol === "https:" ? "wss:" : "ws:";
    const socket = new WebSocket(`${protocol}//${location.host}/ws/market/`);

    socket.onmessage = (event) => {
      const snapshot = JSON.parse(event.data);
      lastMessageAt = Date.now();

      Object.entries(snapshot.ticks || {}).forEach(([symbol, tick]) => {
        updateTicker(symbol, tick);
        if (symbol === currentSymbol) {
          updateCurrentCandle(tick);
        }
      });

      setConnectionHealth(snapshot);
      if (Object.keys(snapshot.ticks || {}).length) {
        document.getElementById("status-last-tick").textContent = new Date().toLocaleTimeString();
      }
    };

    socket.onclose = () => {
      setTimeout(connectSocket, 2000);
    };
  }

  function updateCurrentCandle(tick) {
    if (!candleSeries) return;
    const seconds = TIMEFRAME_SECONDS[currentTimeframe];
    const bucketStart = Math.floor(tick.time / seconds) * seconds;

    if (lastCandle && bucketStart < lastCandle.time) {
      return; // stale tick that raced a symbol/timeframe switch — drop it
    }

    if (lastCandle && lastCandle.time === bucketStart) {
      lastCandle.high = Math.max(lastCandle.high, tick.bid);
      lastCandle.low = Math.min(lastCandle.low, tick.bid);
      lastCandle.close = tick.bid;
    } else {
      lastCandle = { time: bucketStart, open: tick.bid, high: tick.bid, low: tick.bid, close: tick.bid };
    }
    candleSeries.update(lastCandle);
  }

  function loadCandles(symbol, timeframe) {
    return fetch(`/api/candles/?symbol=${encodeURIComponent(symbol)}&timeframe=${timeframe}&count=300`)
      .then((r) => r.json())
      .then((data) => {
        candleSeries.setData(data.candles);
        lastCandle = data.candles.length ? { ...data.candles[data.candles.length - 1] } : null;
      });
  }

  function initChart() {
    const isDark = document.documentElement.getAttribute("data-theme") === "dark";
    const chart = LightweightCharts.createChart(chartContainer, {
      layout: {
        background: { color: "transparent" },
        textColor: isDark ? "#e8e9ed" : "#1a1d23",
      },
      grid: {
        vertLines: { color: isDark ? "#272b36" : "#e2e4e9" },
        horzLines: { color: isDark ? "#272b36" : "#e2e4e9" },
      },
      timeScale: { timeVisible: true, secondsVisible: false },
      width: chartContainer.clientWidth,
      height: 420,
    });
    candleSeries = chart.addCandlestickSeries({
      upColor: "#35c56a",
      downColor: "#e8605f",
      borderVisible: false,
      wickUpColor: "#35c56a",
      wickDownColor: "#e8605f",
    });

    window.addEventListener("resize", () => {
      chart.applyOptions({ width: chartContainer.clientWidth });
    });

    loadCandles(currentSymbol, currentTimeframe);

    document.getElementById("chart-symbol").addEventListener("change", (e) => {
      currentSymbol = e.target.value;
      loadCandles(currentSymbol, currentTimeframe);
    });

    document.querySelectorAll("#timeframe-switcher button").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("#timeframe-switcher button").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        currentTimeframe = btn.dataset.tf;
        loadCandles(currentSymbol, currentTimeframe);
      });
    });
  }

  initChart();
  connectSocket();
})();
