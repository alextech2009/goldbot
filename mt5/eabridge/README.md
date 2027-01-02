# mt5/eabridge — the Mac EA bridge

Lets GoldBot trade through a real MetaTrader 5 terminal on macOS, where the
official `MetaTrader5` Python package doesn't exist. A small MQL5 Expert
Advisor (`ea/GoldBotBridge.mq5`) runs inside the Mac MT5 terminal and talks
to a Python server this package runs (`server.py`), over a plain TCP socket
(`transport_socket.py`) with a file-based fallback (`transport_file.py`) if
the socket can't connect.

This package has **no imports from the rest of GoldBot** — it only needs
the Python standard library, and the MQL5 EA only needs what ships with any
MT5 terminal. `mt5/eabridge_client.py`, one level up, is the only file that
wires it into GoldBot's own `MT5Client` interface (reading the port/token
from GoldBot's settings and translating the bridge's plain dicts into
GoldBot's dataclasses).

## Why Python is the server

MQL5 only has `SocketCreate`/`SocketConnect` — a client socket, never a
listener. So the EA always dials out to Python; Python never dials the EA.
That also means: start GoldBot (which starts listening) *before* attaching
the EA to a chart, or the EA's first connection attempt will fail and it
will keep retrying once a second until GoldBot is up.

## Installing the EA

GoldBot's Settings page ("Mac EA bridge setup") can do step 1 for you —
"Install EA file" copies `ea/GoldBotBridge.mq5` straight into the detected
terminal's `MQL5/Experts/` folder, and "Open / bring forward MT5" launches
the app (`ea_install.py`, `terminal_launch.py`). Everything from opening
MetaEditor onward still needs your hands — there's no confirmed headless
way to drive MetaEditor's own compiler from inside the Mac app's Wine
wrapper.

1. Copy `ea/GoldBotBridge.mq5` into your MT5 data folder's
   `MQL5/Experts/` directory (the Settings button above does this, or do
   it by hand — MetaEditor's File → Open Data Folder gets you there), then
   open and compile it in MetaEditor (F7). A clean compile produces
   `GoldBotBridge.ex5` next to it.
2. In the MT5 terminal, drag the compiled EA onto a chart for the symbol
   you trade (the EA itself is symbol-agnostic — `copy_rates`/`symbol_info`
   etc. all take a symbol parameter — but MT5 requires an EA to be attached
   to some chart to run).
3. On the "Inputs" tab, set:
   - `InpServerHost` — leave as `127.0.0.1` (GoldBot and the terminal run
     on the same Mac).
   - `InpServerPort` — must match GoldBot's **EA bridge port** setting
     (default `53535`).
   - `InpToken` — paste the token GoldBot's connection wizard shows you
     (MAC-06; auto-generated, never typed by hand on the GoldBot side).
   - `InpMaxLotSize` — the EA's own hard cap, independent of GoldBot's risk
     engine (MAC-05).
4. On the "Common" tab, make sure "Allow Algo Trading" is checked.
5. In MT5's Tools → Options → Expert Advisors, tick **"Allow WebRequest
   for listed URL"** and add `127.0.0.1` (or `http://127.0.0.1:53535`) to
   the list, then restart MT5. MQL5 gates raw `Socket*` calls behind this
   same allowlist: without it every connect fails with error 4014
   (`ERR_FUNCTION_NOT_ALLOWED`). "Allow DLL imports" is not needed.
6. Nothing else to choose: the EA always runs a hybrid transport. It tries
   the socket first; if that fails it works over JSON files under
   `MQL5/Files/goldbot_bridge/` (the **Common** Files folder, `FILE_COMMON`),
   retries the socket every 10 s, and switches back up on its own once it
   connects. The chart comment shows which one is live.

### Transport notes

- GoldBot's **EA bridge transport** setting defaults to `auto`: it listens
  on the socket *and* watches the folder, so whichever the EA uses works.
  `socket`/`file` force one only, for testing. With `file` forced, nothing
  listens on the port, and the EA's socket retries fail with error 5272
  (`ERR_NETSOCKET_TOOMANY_OPENED`) — on the Mac (Wine) build that's what a
  refused connection looks like, not a real socket shortage.
- **EA bridge file folder** must point at the Common Files folder. On the
  Mac app it's inside the Wine prefix, whose user is `user`, not your macOS
  name:
  `~/Library/Application Support/net.metaquotes.wine.metatrader5/drive_c/users/user/AppData/Roaming/MetaQuotes/Terminal/Common/Files/goldbot_bridge`
- Every file either side writes is written to a temp name and renamed, so
  no one reads a half-written file. Each Python client takes only the
  responses to its own request ids, so several clients sharing the folder
  don't steal each other's answers.
- In file mode the EA works in priority order each cycle: heartbeat (its
  own 1 s cadence, first), order commands, other reads, a pushed
  `ticks.json` (only on a bid/ask change, at most once a second per
  symbol), then history requests, capped at 150 ms per cycle.
- `copy_rates` takes a `start_pos`; GoldBot fetches in 500-bar chunks and
  caches candles in SQLite (`eabridge_candle_cache.sqlite3` in the data
  folder). Once a symbol/timeframe has enough depth cached, each refresh
  asks only for the last 50 bars.

### Load test (Exness demo, 2 symbols, full run_bot job set, 3 min each)

| | Socket | File |
|---|---|---|
| Heartbeat gap (mean / p95 / max) | 1.12 / 1.25 / 1.39 s | 1.12 / 1.28 / 1.38 s |
| Heartbeat gaps over 2 s | 0 | 0 |
| Requests / failures | 776 / 0 | 291 / 0 (ticks read from `ticks.json`) |
| `copy_rates` p50 / p95 / max | 175 / 246 / 320 ms | 209 / 455 / 672 ms |
| `account_info` p50 / p95 / max | 245 / 259 / 357 ms | 246 / 473 / 499 ms |

Latency on both is set mainly by the EA's 250 ms timer, which is how often
it checks for work.

## Reliability rules (MAC-04), enforced independently on both sides

- Every request carries an id and a timestamp. A request older than 10
  seconds when the EA gets round to it is refused as stale, not executed.
- A repeated request id is answered once; a retransmit is never
  re-executed.
- The EA pushes a heartbeat roughly once a second. 5 seconds of silence
  means `BridgeServer.is_connected()` goes false — GoldBot's own
  connection-health indicator reflects that, and no new trade opens while
  it's false. Positions already open keep their broker-side SL/TP
  regardless; nothing here touches that.

## EA-side safety net (MAC-05)

Independent of, and in addition to, GoldBot's own Python risk engine — a
compromised or buggy bridge on one side can't fool the other:

- every request's token must match the EA's own `InpToken` input
- `order_send`/`order_modify`/`order_send_pending` are refused if no stop loss is attached
- an order's volume may never exceed `InpMaxLotSize`

## Parity table

Every function the official `MetaTrader5` Python package exposes, the
bridge command that covers it, and its status (condition 3). "Written" means
the protocol message and EA handler exist; none of this has been
live-verified against a real terminal yet — that happens step by step
during Phase 11, in the build order below, each step checked against the
user's Exness demo account before the next one starts.

| Official `MetaTrader5` function | Bridge command | Status |
|---|---|---|
| `initialize()` / `login()` | *(n/a)* | Not covered: the Mac terminal is already logged in directly; the bridge talks to whatever account that terminal is running, it doesn't log in on GoldBot's behalf. |
| `shutdown()` | *(n/a)* | `EABridgeClient.disconnect()` stops the Python server; nothing is sent to the EA. |
| `version()` | `terminal_info` | Written — build number included in the result. |
| `last_error()` | *(n/a)* | Not a separate command: every response carries its own `error`/`retcode` instead. |
| `account_info()` | `account_info` | Written — connection group (step 1). |
| `terminal_info()` | `terminal_info` | Written — connection group (step 1). |
| `symbols_total()` | *(n/a)* | Not separate: it's `len(symbols_get result)`. |
| `symbols_get()` | `symbols_get` | Written — symbols/ticks group (step 2). |
| `symbol_select()` | *(n/a)* | Not built: unused by GoldBot today (its active symbols are already in Market Watch). |
| `symbol_info()` | `symbol_info` | Written — symbols/ticks group (step 2). |
| `symbol_info_tick()` | `symbol_info_tick` | Written — symbols/ticks group (step 2). |
| `market_book_add/get/release()` | *(n/a)* | Out of scope — not requested; GoldBot has no order-book feature. |
| `copy_rates_from/from_pos/range()` | `copy_rates` | Live-verified (step 3). Takes a timeframe, count and `start_pos`, matching `copy_rates_from_pos`'s shape; a date-range variant can reuse the same command with extra params later if needed. |
| `copy_ticks_from/range()` | `copy_ticks` | Written — candles group (step 3). |
| `orders_total()` | *(n/a)* | Not separate: it's `len(orders_get result)`. |
| `orders_get()` | `orders_get` | Written — positions/orders/history group (step 4). |
| `positions_total()` | *(n/a)* | Not separate: it's `len(positions_get result)`. |
| `positions_get()` | `positions_get` | Written — positions/orders/history group (step 4). |
| `history_orders_total()` | *(n/a)* | Not separate: it's `len(history_orders_get result)`. |
| `history_orders_get()` | `history_orders_get` | Written — positions/orders/history group (step 4). |
| `history_deals_total()` | *(n/a)* | Not separate: it's `len(history_deals_get result)`. |
| `history_deals_get()` | `history_deals_get` | Written — positions/orders/history group (step 4). |
| `order_calc_margin()` | `order_calc_margin` | Written — margin/profit/check group (step 5). |
| `order_calc_profit()` | `order_calc_profit` | Written — margin/profit/check group (step 5). |
| `order_check()` | `order_check` | Written — margin/profit/check group (step 5). |
| `order_send()` (open) | `order_send` | Live-verified (step 6): 0.01 lot XAUUSDm buy with SL/TP on the Exness demo, retcode 10009. The EA's own refusals were checked too: no SL → -3, 5 lots over the 1.0 cap → -4. |
| `order_send()` (SL/TP modify) | `order_modify` | Live-verified (step 6): SL moved on the open position, retcode 10009, new SL read back from `positions_get`. |
| `order_send()` (close/partial close) | `position_close` | Live-verified (step 6) for a full close, retcode 10009. Partial close written, not yet live-tested. |
| `order_send()` (`TRADE_ACTION_PENDING`, BUY_LIMIT/SELL_LIMIT) | `order_send_pending` | Written for message-1 item 6 ("limit orders") — mirrors `order_send`'s own no-SL/volume-cap refusals. **Not yet live-verified**: needs a real check that a placed limit order shows up via `orders_get`, and that GoldBot's own fill-detection (matching an untracked position by symbol/direction/volume/sl/tp once the order leaves the pending list — `execution.pipeline._resolve_pending_limit_orders`) actually finds it once it triggers on a real demo account. |
| `order_send()` (`TRADE_ACTION_REMOVE`) | `order_cancel` | Written alongside `order_send_pending`, same live-verification gap. |

Update the "Status" column to "Live-verified" as each build-order step
passes its manual check against the real terminal.
