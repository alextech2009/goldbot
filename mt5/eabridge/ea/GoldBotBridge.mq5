//+------------------------------------------------------------------+
//|                                               GoldBotBridge.mq5   |
//|  MAC-02: the EA half of mt5/eabridge/.                            |
//|                                                                    |
//|  Connects OUT to GoldBot's Python bridge server (MQL5 has no      |
//|  listen socket, so the EA always dials the Python side, never the |
//|  other way round — MAC-03), sends a 1-second heartbeat, and       |
//|  executes the commands the server sends it.                       |
//|                                                                    |
//|  Every command is checked against this EA's own safety net BEFORE |
//|  it touches the market (MAC-05) — a second, independent layer      |
//|  underneath GoldBot's own Python risk engine, not a replacement    |
//|  for it:                                                           |
//|    - the request's token must match InpToken                      |
//|    - the request must be no older than MAX_MESSAGE_AGE_SECONDS     |
//|    - the same request id is only ever executed once                |
//|    - order_send/order_modify must carry a non-zero stop loss       |
//|    - order volume may never exceed InpMaxLotSize                   |
//|                                                                    |
//|  Wire protocol: mt5/eabridge/protocol.py. One JSON object per      |
//|  line, newline-delimited, over a plain TCP socket (or, if          |
//|  InpUseFileFallback is set, over files under MQL5/Files/           |
//|  goldbot_bridge/ — see transport_file.py for that layout).         |
//+------------------------------------------------------------------+
#property strict
#property version   "1.00"

#include <Trade\Trade.mqh>
CTrade trade;

//--- inputs -------------------------------------------------------------
input string InpServerHost      = "127.0.0.1";
input int    InpServerPort      = 53535;
input string InpToken           = "";     // paste the token GoldBot's connection wizard shows you
input double InpMaxLotSize      = 1.0;    // EA-side hard cap (MAC-05), independent of GoldBot's risk engine
input bool   InpUseFileFallback = false;  // set true only if the socket can't connect (see README.md)
input int    InpDeviationPoints = 20;

//--- protocol constants (mirrors mt5/eabridge/protocol.py — keep in sync)
#define MAX_MESSAGE_AGE_SECONDS     10
#define HEARTBEAT_INTERVAL_SECONDS  1

//--- bridge-local retcodes (mirrors protocol.py's RETCODE_* constants) ---
#define RETCODE_BAD_TOKEN        -1
#define RETCODE_STALE_REQUEST    -2
#define RETCODE_NO_SL            -3
#define RETCODE_VOLUME_OVER_CAP  -4
#define RETCODE_UNKNOWN_COMMAND  -5

int      g_socket          = INVALID_HANDLE;
string   g_rxBuffer        = "";
string   g_lastProcessedId = "";
string   g_fileDir         = "goldbot_bridge\\";

//+------------------------------------------------------------------+
//| Expert initialization                                              |
//+------------------------------------------------------------------+
int OnInit()
{
   if(InpToken == "")
   {
      Print("GoldBotBridge: InpToken is empty. Paste the token GoldBot's setup wizard shows you.");
      return(INIT_PARAMETERS_INCORRECT);
   }

   if(InpUseFileFallback)
   {
      FolderCreate(g_fileDir + "to_ea");
      FolderCreate(g_fileDir + "from_ea");
      Print("GoldBotBridge: using the file-fallback transport under MQL5\\Files\\", g_fileDir);
   }
   else
   {
      ConnectSocket();
   }

   EventSetTimer(HEARTBEAT_INTERVAL_SECONDS);
   return(INIT_SUCCEEDED);
}

void OnDeinit(const int reason)
{
   EventKillTimer();
   if(g_socket != INVALID_HANDLE)
   {
      SocketClose(g_socket);
      g_socket = INVALID_HANDLE;
   }
}

//+------------------------------------------------------------------+
//| Socket connect/reconnect                                           |
//+------------------------------------------------------------------+
void ConnectSocket()
{
   g_socket = SocketCreate();
   if(g_socket == INVALID_HANDLE)
   {
      Print("GoldBotBridge: SocketCreate failed, error ", GetLastError());
      return;
   }
   if(!SocketConnect(g_socket, InpServerHost, InpServerPort, 5000))
   {
      Print("GoldBotBridge: could not connect to ", InpServerHost, ":", InpServerPort,
            " (error ", GetLastError(), "). Will retry on the next heartbeat tick, ",
            "or set InpUseFileFallback=true and re-attach if this keeps failing.");
      SocketClose(g_socket);
      g_socket = INVALID_HANDLE;
      return;
   }
   Print("GoldBotBridge: connected to the bridge server at ", InpServerHost, ":", InpServerPort);
   SendHello();
}

//+------------------------------------------------------------------+
//| Timer: heartbeat + (socket mode) retry connect + poll inbound      |
//+------------------------------------------------------------------+
void OnTimer()
{
   if(InpUseFileFallback)
   {
      SendHeartbeatFile();
      PollRequestFiles();
      return;
   }

   if(g_socket == INVALID_HANDLE || !SocketIsConnected(g_socket))
   {
      if(g_socket != INVALID_HANDLE)
         SocketClose(g_socket);
      g_socket = INVALID_HANDLE;
      ConnectSocket();
      if(g_socket == INVALID_HANDLE)
         return;
   }

   SendHeartbeatSocket();
   PollSocket();
}

//+------------------------------------------------------------------+
//| Outbound: hello + heartbeat                                        |
//+------------------------------------------------------------------+
string BuildHelloJson()
{
   long login = AccountInfoInteger(ACCOUNT_LOGIN);
   int build = TerminalInfoInteger(TERMINAL_BUILD);
   return StringFormat(
      "{\"type\":\"hello\",\"token\":\"%s\",\"account_login\":%d,\"terminal_build\":%d,\"ts\":%d}",
      JsonEscape(InpToken), login, build, (int)TimeGMT());
}

string BuildHeartbeatJson()
{
   long login = AccountInfoInteger(ACCOUNT_LOGIN);
   double balance = AccountInfoDouble(ACCOUNT_BALANCE);
   return StringFormat(
      "{\"type\":\"heartbeat\",\"ts\":%d,\"account\":{\"login\":%d,\"balance\":%.2f}}",
      (int)TimeGMT(), login, balance);
}

void SendHello()      { SocketSendLine(g_socket, BuildHelloJson()); }
void SendHeartbeatSocket() { if(g_socket != INVALID_HANDLE) SocketSendLine(g_socket, BuildHeartbeatJson()); }

void SendHeartbeatFile()
{
   int handle = FileOpen(g_fileDir + "heartbeat.json", FILE_WRITE | FILE_TXT | FILE_ANSI | FILE_COMMON);
   if(handle == INVALID_HANDLE) return;
   FileWriteString(handle, BuildHeartbeatJson());
   FileClose(handle);
}

//+------------------------------------------------------------------+
//| Socket I/O                                                         |
//+------------------------------------------------------------------+
void SocketSendLine(int sock, string line)
{
   if(sock == INVALID_HANDLE) return;
   string withNewline = line + "\n";
   uchar bytes[];
   int len = StringToCharArray(withNewline, bytes, 0, -1, CP_UTF8) - 1; // drop the trailing NUL
   if(len <= 0) return;
   if(SocketSend(sock, bytes, len) < 0)
   {
      Print("GoldBotBridge: SocketSend failed, error ", GetLastError());
      SocketClose(sock);
      g_socket = INVALID_HANDLE;
   }
}

void PollSocket()
{
   if(g_socket == INVALID_HANDLE) return;
   uint available = SocketIsReadable(g_socket);
   if(available == 0) return;

   uchar buf[];
   ArrayResize(buf, (int)available);
   int got = SocketRead(g_socket, buf, (int)available, 100);
   if(got <= 0) return;

   g_rxBuffer += CharArrayToString(buf, 0, got, CP_UTF8);
   int newlinePos;
   while((newlinePos = StringFind(g_rxBuffer, "\n")) >= 0)
   {
      string line = StringSubstr(g_rxBuffer, 0, newlinePos);
      g_rxBuffer = StringSubstr(g_rxBuffer, newlinePos + 1);
      StringTrimLeft(line);
      StringTrimRight(line);
      if(StringLen(line) > 0)
         ProcessLine(line, false);
   }
}

//+------------------------------------------------------------------+
//| File-fallback I/O                                                  |
//+------------------------------------------------------------------+
void PollRequestFiles()
{
   string filename;
   long search = FileFindFirst(g_fileDir + "to_ea\\*.json", filename, FILE_COMMON);
   if(search == INVALID_HANDLE) return;

   do
   {
      string path = g_fileDir + "to_ea\\" + filename;
      int handle = FileOpen(path, FILE_READ | FILE_TXT | FILE_ANSI | FILE_COMMON);
      if(handle != INVALID_HANDLE)
      {
         string line = "";
         while(!FileIsEnding(handle))
            line += FileReadString(handle);
         FileClose(handle);
         FileDelete(path, FILE_COMMON);
         if(StringLen(line) > 0)
            ProcessLine(line, true);
      }
   }
   while(FileFindNext(search, filename));
   FileFindClose(search);
}

void SendResponseFile(string id, string json)
{
   int handle = FileOpen(g_fileDir + "from_ea\\" + id + ".json", FILE_WRITE | FILE_TXT | FILE_ANSI | FILE_COMMON);
   if(handle == INVALID_HANDLE) return;
   FileWriteString(handle, json);
   FileClose(handle);
}

//+------------------------------------------------------------------+
//| Dispatch                                                            |
//+------------------------------------------------------------------+
void ProcessLine(string line, bool viaFile)
{
   string id      = JsonStringValue(line, "id");
   string command = JsonStringValue(line, "command");
   string token   = JsonStringValue(line, "token");
   string paramsJson = JsonObjectValue(line, "params");
   long   ts      = (long)JsonNumberValue(line, "ts");

   if(id == "" || command == "")
      return; // not a request we understand (could be our own hello/heartbeat echoed back on a loopback test)

   if(token != InpToken)
   {
      SendResult(id, command, false, "", RETCODE_BAD_TOKEN, viaFile);
      return;
   }
   if(ts > 0 && (TimeGMT() - (datetime)ts) > MAX_MESSAGE_AGE_SECONDS)
   {
      SendResult(id, command, false, "", RETCODE_STALE_REQUEST, viaFile);
      return;
   }
   if(id == g_lastProcessedId)
      return; // MAC-04: a repeated id is answered once, not re-executed
   g_lastProcessedId = id;

   Dispatch(id, command, paramsJson, viaFile);
}

void Dispatch(string id, string command, string params, bool viaFile)
{
   if(command == "account_info")      { DoAccountInfo(id, viaFile); return; }
   if(command == "terminal_info")     { DoTerminalInfo(id, viaFile); return; }
   if(command == "symbols_get")       { DoSymbolsGet(id, viaFile); return; }
   if(command == "symbol_info")       { DoSymbolInfo(id, params, viaFile); return; }
   if(command == "symbol_info_tick")  { DoSymbolInfoTick(id, params, viaFile); return; }
   if(command == "copy_rates")        { DoCopyRates(id, params, viaFile); return; }
   if(command == "copy_ticks")        { DoCopyTicks(id, params, viaFile); return; }
   if(command == "positions_get")     { DoPositionsGet(id, viaFile); return; }
   if(command == "orders_get")        { DoOrdersGet(id, viaFile); return; }
   if(command == "history_orders_get"){ DoHistoryOrdersGet(id, params, viaFile); return; }
   if(command == "history_deals_get") { DoHistoryDealsGet(id, params, viaFile); return; }
   if(command == "order_calc_margin") { DoOrderCalcMargin(id, params, viaFile); return; }
   if(command == "order_calc_profit") { DoOrderCalcProfit(id, params, viaFile); return; }
   if(command == "order_check")       { DoOrderCheck(id, params, viaFile); return; }
   if(command == "order_send")        { DoOrderSend(id, params, viaFile); return; }
   if(command == "order_modify")      { DoOrderModify(id, params, viaFile); return; }
   if(command == "position_close")    { DoPositionClose(id, params, viaFile); return; }

   SendResult(id, command, false, "", RETCODE_UNKNOWN_COMMAND, viaFile);
}

//+------------------------------------------------------------------+
//| Handlers — read-only account/market data                           |
//+------------------------------------------------------------------+
void DoAccountInfo(string id, bool viaFile)
{
   string result = StringFormat(
      "{\"login\":%d,\"balance\":%.2f,\"equity\":%.2f,\"currency\":\"%s\",\"leverage\":%d," +
      "\"is_demo\":%s,\"margin\":%.2f,\"margin_free\":%.2f,\"margin_level\":%.2f}",
      AccountInfoInteger(ACCOUNT_LOGIN), AccountInfoDouble(ACCOUNT_BALANCE), AccountInfoDouble(ACCOUNT_EQUITY),
      AccountInfoString(ACCOUNT_CURRENCY), AccountInfoInteger(ACCOUNT_LEVERAGE),
      (AccountInfoInteger(ACCOUNT_TRADE_MODE) == ACCOUNT_TRADE_MODE_DEMO ? "true" : "false"),
      AccountInfoDouble(ACCOUNT_MARGIN), AccountInfoDouble(ACCOUNT_MARGIN_FREE), AccountInfoDouble(ACCOUNT_MARGIN_LEVEL));
   SendResult(id, "account_info", true, result, 0, viaFile);
}

void DoTerminalInfo(string id, bool viaFile)
{
   string result = StringFormat(
      "{\"build\":%d,\"connected\":%s,\"trade_allowed\":%s,\"path\":\"%s\"}",
      TerminalInfoInteger(TERMINAL_BUILD),
      (TerminalInfoInteger(TERMINAL_CONNECTED) ? "true" : "false"),
      (TerminalInfoInteger(TERMINAL_TRADE_ALLOWED) ? "true" : "false"),
      JsonEscape(TerminalInfoString(TERMINAL_DATA_PATH)));
   SendResult(id, "terminal_info", true, result, 0, viaFile);
}

void DoSymbolsGet(string id, bool viaFile)
{
   string items = "";
   int total = SymbolsTotal(true);
   for(int i = 0; i < total; i++)
   {
      string name = SymbolName(i, true);
      if(items != "") items += ",";
      items += SymbolInfoJson(name);
   }
   SendResult(id, "symbols_get", true, "[" + items + "]", 0, viaFile);
}

void DoSymbolInfo(string id, string params, bool viaFile)
{
   string symbol = JsonStringValue(params, "symbol");
   SendResult(id, "symbol_info", true, SymbolInfoJson(symbol), 0, viaFile);
}

string SymbolInfoJson(string symbol)
{
   return StringFormat(
      "{\"name\":\"%s\",\"description\":\"%s\",\"digits\":%d,\"point\":%.8f," +
      "\"contract_size\":%.2f,\"tick_value\":%.4f,\"trade_stops_level\":%d," +
      "\"volume_min\":%.2f,\"volume_max\":%.2f,\"volume_step\":%.2f}",
      symbol, JsonEscape(SymbolInfoString(symbol, SYMBOL_DESCRIPTION)), (int)SymbolInfoInteger(symbol, SYMBOL_DIGITS),
      SymbolInfoDouble(symbol, SYMBOL_POINT), SymbolInfoDouble(symbol, SYMBOL_TRADE_CONTRACT_SIZE),
      SymbolInfoDouble(symbol, SYMBOL_TRADE_TICK_VALUE), (int)SymbolInfoInteger(symbol, SYMBOL_TRADE_STOPS_LEVEL),
      SymbolInfoDouble(symbol, SYMBOL_VOLUME_MIN), SymbolInfoDouble(symbol, SYMBOL_VOLUME_MAX),
      SymbolInfoDouble(symbol, SYMBOL_VOLUME_STEP));
}

void DoSymbolInfoTick(string id, string params, bool viaFile)
{
   string symbol = JsonStringValue(params, "symbol");
   MqlTick tick;
   if(!SymbolInfoTick(symbol, tick))
   {
      SendResult(id, "symbol_info_tick", false, "", RETCODE_UNKNOWN_COMMAND, viaFile);
      return;
   }
   string result = StringFormat("{\"symbol\":\"%s\",\"bid\":%.5f,\"ask\":%.5f,\"time\":%d}",
                                 symbol, tick.bid, tick.ask, (int)tick.time);
   SendResult(id, "symbol_info_tick", true, result, 0, viaFile);
}

void DoCopyRates(string id, string params, bool viaFile)
{
   string symbol = JsonStringValue(params, "symbol");
   string timeframe = JsonStringValue(params, "timeframe");
   int count = (int)JsonNumberValue(params, "count");
   ENUM_TIMEFRAMES tf = TimeframeFromString(timeframe);

   MqlRates rates[];
   int copied = CopyRates(symbol, tf, 0, count, rates);
   string items = "";
   for(int i = 0; i < copied; i++)
   {
      if(items != "") items += ",";
      items += StringFormat("{\"time\":%d,\"open\":%.5f,\"high\":%.5f,\"low\":%.5f,\"close\":%.5f,\"volume\":%d}",
                             (int)rates[i].time, rates[i].open, rates[i].high, rates[i].low, rates[i].close,
                             (int)rates[i].tick_volume);
   }
   SendResult(id, "copy_rates", true, "[" + items + "]", 0, viaFile);
}

void DoCopyTicks(string id, string params, bool viaFile)
{
   string symbol = JsonStringValue(params, "symbol");
   int count = (int)JsonNumberValue(params, "count");
   MqlTick ticks[];
   int copied = CopyTicks(symbol, ticks, COPY_TICKS_ALL, 0, count);
   string items = "";
   for(int i = 0; i < copied; i++)
   {
      if(items != "") items += ",";
      items += StringFormat("{\"time\":%d,\"bid\":%.5f,\"ask\":%.5f}", (int)ticks[i].time, ticks[i].bid, ticks[i].ask);
   }
   SendResult(id, "copy_ticks", true, "[" + items + "]", 0, viaFile);
}

//+------------------------------------------------------------------+
//| Handlers — positions / orders / history                            |
//+------------------------------------------------------------------+
void DoPositionsGet(string id, bool viaFile)
{
   string items = "";
   int total = PositionsTotal();
   for(int i = 0; i < total; i++)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0) continue;
      if(items != "") items += ",";
      items += StringFormat(
         "{\"ticket\":%d,\"symbol\":\"%s\",\"direction\":\"%s\",\"volume\":%.2f," +
         "\"open_price\":%.5f,\"sl\":%.5f,\"tp\":%.5f,\"profit\":%.2f,\"magic\":%d}",
         ticket, PositionGetString(POSITION_SYMBOL),
         (PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY ? "buy" : "sell"),
         PositionGetDouble(POSITION_VOLUME), PositionGetDouble(POSITION_PRICE_OPEN),
         PositionGetDouble(POSITION_SL), PositionGetDouble(POSITION_TP),
         PositionGetDouble(POSITION_PROFIT), (int)PositionGetInteger(POSITION_MAGIC));
   }
   SendResult(id, "positions_get", true, "[" + items + "]", 0, viaFile);
}

void DoOrdersGet(string id, bool viaFile)
{
   string items = "";
   int total = OrdersTotal();
   for(int i = 0; i < total; i++)
   {
      ulong ticket = OrderGetTicket(i);
      if(ticket == 0) continue;
      if(items != "") items += ",";
      items += StringFormat("{\"ticket\":%d,\"symbol\":\"%s\",\"volume\":%.2f,\"price_open\":%.5f,\"sl\":%.5f,\"tp\":%.5f}",
                             ticket, OrderGetString(ORDER_SYMBOL), OrderGetDouble(ORDER_VOLUME_CURRENT),
                             OrderGetDouble(ORDER_PRICE_OPEN), OrderGetDouble(ORDER_SL), OrderGetDouble(ORDER_TP));
   }
   SendResult(id, "orders_get", true, "[" + items + "]", 0, viaFile);
}

void DoHistoryOrdersGet(string id, string params, bool viaFile)
{
   int days = (int)JsonNumberValue(params, "days");
   if(days <= 0) days = 30;
   HistorySelect(TimeCurrent() - days * 86400, TimeCurrent());
   string items = "";
   int total = HistoryOrdersTotal();
   for(int i = 0; i < total; i++)
   {
      ulong ticket = HistoryOrderGetTicket(i);
      if(ticket == 0) continue;
      if(items != "") items += ",";
      items += StringFormat("{\"ticket\":%d,\"symbol\":\"%s\",\"volume\":%.2f,\"price_open\":%.5f}",
                             ticket, HistoryOrderGetString(ticket, ORDER_SYMBOL),
                             HistoryOrderGetDouble(ticket, ORDER_VOLUME_INITIAL),
                             HistoryOrderGetDouble(ticket, ORDER_PRICE_OPEN));
   }
   SendResult(id, "history_orders_get", true, "[" + items + "]", 0, viaFile);
}

void DoHistoryDealsGet(string id, string params, bool viaFile)
{
   int days = (int)JsonNumberValue(params, "days");
   if(days <= 0) days = 30;
   HistorySelect(TimeCurrent() - days * 86400, TimeCurrent());
   string items = "";
   int total = HistoryDealsTotal();
   for(int i = 0; i < total; i++)
   {
      ulong ticket = HistoryDealGetTicket(i);
      if(ticket == 0) continue;
      if(items != "") items += ",";
      items += StringFormat("{\"ticket\":%d,\"symbol\":\"%s\",\"volume\":%.2f,\"price\":%.5f,\"profit\":%.2f}",
                             ticket, HistoryDealGetString(ticket, DEAL_SYMBOL),
                             HistoryDealGetDouble(ticket, DEAL_VOLUME), HistoryDealGetDouble(ticket, DEAL_PRICE),
                             HistoryDealGetDouble(ticket, DEAL_PROFIT));
   }
   SendResult(id, "history_deals_get", true, "[" + items + "]", 0, viaFile);
}

//+------------------------------------------------------------------+
//| Handlers — margin/profit calc, order check                         |
//+------------------------------------------------------------------+
void DoOrderCalcMargin(string id, string params, bool viaFile)
{
   string symbol = JsonStringValue(params, "symbol");
   string direction = JsonStringValue(params, "direction");
   double volume = JsonNumberValue(params, "volume");
   double price = JsonNumberValue(params, "price");
   ENUM_ORDER_TYPE type = (direction == "sell" ? ORDER_TYPE_SELL : ORDER_TYPE_BUY);

   double margin = 0.0;
   if(!OrderCalcMargin(type, symbol, volume, price, margin))
   {
      SendResult(id, "order_calc_margin", false, "", RETCODE_UNKNOWN_COMMAND, viaFile);
      return;
   }
   SendResult(id, "order_calc_margin", true, StringFormat("{\"margin\":%.2f}", margin), 0, viaFile);
}

void DoOrderCalcProfit(string id, string params, bool viaFile)
{
   string symbol = JsonStringValue(params, "symbol");
   string direction = JsonStringValue(params, "direction");
   double volume = JsonNumberValue(params, "volume");
   double openPrice = JsonNumberValue(params, "open_price");
   double closePrice = JsonNumberValue(params, "close_price");
   ENUM_ORDER_TYPE type = (direction == "sell" ? ORDER_TYPE_SELL : ORDER_TYPE_BUY);

   double profit = 0.0;
   if(!OrderCalcProfit(type, symbol, volume, openPrice, closePrice, profit))
   {
      SendResult(id, "order_calc_profit", false, "", RETCODE_UNKNOWN_COMMAND, viaFile);
      return;
   }
   SendResult(id, "order_calc_profit", true, StringFormat("{\"profit\":%.2f}", profit), 0, viaFile);
}

void DoOrderCheck(string id, string params, bool viaFile)
{
   string symbol = JsonStringValue(params, "symbol");
   string direction = JsonStringValue(params, "direction");
   double volume = JsonNumberValue(params, "volume");
   double price = JsonNumberValue(params, "price");
   double sl = JsonNumberValue(params, "sl");
   double tp = JsonNumberValue(params, "tp");

   MqlTradeRequest request;
   MqlTradeCheckResult check;
   ZeroMemory(request);
   ZeroMemory(check);
   request.action = TRADE_ACTION_DEAL;
   request.symbol = symbol;
   request.volume = volume;
   request.type = (direction == "sell" ? ORDER_TYPE_SELL : ORDER_TYPE_BUY);
   request.price = price;
   request.sl = sl;
   request.tp = tp;
   request.deviation = InpDeviationPoints;

   bool ok = OrderCheck(request, check);
   string result = StringFormat("{\"ok\":%s,\"retcode\":%d,\"margin\":%.2f,\"free_margin\":%.2f}",
                                 (ok ? "true" : "false"), check.retcode, check.margin, check.margin_free);
   SendResult(id, "order_check", true, result, (int)check.retcode, viaFile);
}

//+------------------------------------------------------------------+
//| Handlers — order placement (MAC-05 safety net applies here)        |
//+------------------------------------------------------------------+
void DoOrderSend(string id, string params, bool viaFile)
{
   string symbol = JsonStringValue(params, "symbol");
   string direction = JsonStringValue(params, "direction");
   double volume = JsonNumberValue(params, "volume");
   double price = JsonNumberValue(params, "price");
   double sl = JsonNumberValue(params, "sl");
   double tp = JsonNumberValue(params, "tp");
   long magic = (long)JsonNumberValue(params, "magic");
   string comment = JsonStringValue(params, "comment");

   if(sl <= 0.0)
   {
      SendResult(id, "order_send", false, "", RETCODE_NO_SL, viaFile);
      return;
   }
   if(volume > InpMaxLotSize)
   {
      SendResult(id, "order_send", false, "", RETCODE_VOLUME_OVER_CAP, viaFile);
      return;
   }

   trade.SetExpertMagicNumber(magic);
   trade.SetDeviationInPoints(InpDeviationPoints);
   bool ok = (direction == "sell")
      ? trade.Sell(volume, symbol, price, sl, tp, comment)
      : trade.Buy(volume, symbol, price, sl, tp, comment);

   uint retcode = trade.ResultRetcode();
   string result = StringFormat("{\"ticket\":%d,\"retcode\":%d}", (ok ? (long)trade.ResultOrder() : 0), retcode);
   SendResult(id, "order_send", ok, result, (int)retcode, viaFile);
}

void DoOrderModify(string id, string params, bool viaFile)
{
   ulong ticket = (ulong)JsonNumberValue(params, "ticket");
   double sl = JsonNumberValue(params, "sl");
   double tp = JsonNumberValue(params, "tp");

   if(sl <= 0.0)
   {
      SendResult(id, "order_modify", false, "", RETCODE_NO_SL, viaFile);
      return;
   }
   if(!PositionSelectByTicket(ticket))
   {
      SendResult(id, "order_modify", false, "", RETCODE_UNKNOWN_COMMAND, viaFile);
      return;
   }

   bool ok = trade.PositionModify(ticket, sl, tp);
   uint retcode = trade.ResultRetcode();
   SendResult(id, "order_modify", ok, StringFormat("{\"retcode\":%d}", retcode), (int)retcode, viaFile);
}

void DoPositionClose(string id, string params, bool viaFile)
{
   ulong ticket = (ulong)JsonNumberValue(params, "ticket");
   double volume = JsonNumberValue(params, "volume"); // 0 means "close fully"

   bool ok = (volume > 0.0) ? trade.PositionClosePartial(ticket, volume) : trade.PositionClose(ticket);
   uint retcode = trade.ResultRetcode();
   SendResult(id, "position_close", ok, StringFormat("{\"retcode\":%d}", retcode), (int)retcode, viaFile);
}

//+------------------------------------------------------------------+
//| Outbound responses                                                  |
//+------------------------------------------------------------------+
void SendResult(string id, string command, bool ok, string resultJson, int retcode, bool viaFile)
{
   string errorField = ok ? "null" : StringFormat("\"%s\"", JsonEscape(BridgeErrorMessage(retcode)));
   string resultField = (resultJson == "") ? "null" : resultJson;
   string line = StringFormat(
      "{\"type\":\"response\",\"id\":\"%s\",\"command\":\"%s\",\"ok\":%s,\"result\":%s,\"error\":%s,\"retcode\":%d,\"ts\":%d}",
      id, command, (ok ? "true" : "false"), resultField, errorField, retcode, (int)TimeGMT());

   if(viaFile)
      SendResponseFile(id, line);
   else
      SocketSendLine(g_socket, line);
}

string BridgeErrorMessage(int retcode)
{
   switch(retcode)
   {
      case RETCODE_BAD_TOKEN:       return "Wrong bridge token.";
      case RETCODE_STALE_REQUEST:   return "Request was older than 10 seconds when it arrived.";
      case RETCODE_NO_SL:           return "No stop loss was attached to this order.";
      case RETCODE_VOLUME_OVER_CAP: return "Volume is above this EA's configured maximum.";
      case RETCODE_UNKNOWN_COMMAND: return "Unknown command, or the underlying MT5 call failed.";
      default:                      return "Trade server rejected the request.";
   }
}

//+------------------------------------------------------------------+
//| Tiny flat-JSON helpers (every params/result object in this        |
//| protocol is one level deep — see protocol.py — so a full parser    |
//| is unnecessary; this reads one "key": value pair at a time).       |
//+------------------------------------------------------------------+
string JsonEscape(string s)
{
   StringReplace(s, "\\", "\\\\");
   StringReplace(s, "\"", "\\\"");
   return s;
}

string JsonStringValue(string json, string key)
{
   string needle = "\"" + key + "\":\"";
   int start = StringFind(json, needle);
   if(start < 0) return "";
   start += StringLen(needle);
   int end = StringFind(json, "\"", start);
   if(end < 0) return "";
   return StringSubstr(json, start, end - start);
}

double JsonNumberValue(string json, string key)
{
   string needle = "\"" + key + "\":";
   int start = StringFind(json, needle);
   if(start < 0) return 0.0;
   start += StringLen(needle);
   int end = start;
   int len = StringLen(json);
   while(end < len)
   {
      ushort ch = StringGetCharacter(json, end);
      if(ch == ',' || ch == '}' || ch == ']') break;
      end++;
   }
   string token = StringSubstr(json, start, end - start);
   StringTrimLeft(token);
   StringTrimRight(token);
   return StringToDouble(token);
}

string JsonObjectValue(string json, string key)
{
   string needle = "\"" + key + "\":{";
   int start = StringFind(json, needle);
   if(start < 0) return "{}";
   start += StringLen(needle) - 1; // keep the opening brace
   int depth = 0;
   int len = StringLen(json);
   for(int i = start; i < len; i++)
   {
      ushort ch = StringGetCharacter(json, i);
      if(ch == '{') depth++;
      if(ch == '}')
      {
         depth--;
         if(depth == 0)
            return StringSubstr(json, start, i - start + 1);
      }
   }
   return "{}";
}

ENUM_TIMEFRAMES TimeframeFromString(string tf)
{
   if(tf == "M1")  return PERIOD_M1;
   if(tf == "M5")  return PERIOD_M5;
   if(tf == "M15") return PERIOD_M15;
   if(tf == "H1")  return PERIOD_H1;
   if(tf == "H4")  return PERIOD_H4;
   if(tf == "D1")  return PERIOD_D1;
   return PERIOD_CURRENT;
}
//+------------------------------------------------------------------+
