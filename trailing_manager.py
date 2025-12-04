"""
Trailing Manager - Quản lý SL/TP động thông minh
================================================

Hệ thống kết hợp:
1. Step Trailing: Dời SL lên mỗi 2% khi giá tăng
2. ATR-based Trailing: SL = Đỉnh/Đáy - (ATR × hệ số)
3. Chandelier Exit: 3×ATR từ đỉnh cao nhất
4. MA-based Trailing: SL theo đường MA50
5. Candle Pattern: Tighten SL khi có tín hiệu đảo chiều

Chốt lời phân bổ:
- 50% @ +5% profit
- 50% @ +10% profit  
- 100% @ +50% profit (hoặc trailing đến khi hit SL)
"""

import MetaTrader5 as mt5
from indicators import calculate_atr, calculate_sma, calculate_ema, detect_reversal_candle


class TrailingConfig:
    """Cấu hình cho Trailing Manager"""
    
    # Step Trailing (%)
    STEP_PERCENT = 0.02  # 2% mỗi bước dời SL
    
    # ATR Trailing
    ATR_PERIOD = 14
    ATR_MULTIPLIER = 1.5  # SL = Đỉnh - ATR × 1.5
    CHANDELIER_MULTIPLIER = 3.0  # Chandelier Exit = 3×ATR
    
    # MA Trailing
    MA_PERIOD = 50  # SL theo MA50
    MA_BUFFER_PIPS = 5  # Buffer dưới MA (pips)
    
    # Chốt lời phân bổ
    TP_LEVEL_1 = 0.05  # Chốt 50% @ +5%
    TP_LEVEL_2 = 0.10  # Chốt 50% còn lại @ +10%
    TP_LEVEL_3 = 0.50  # Chốt hết @ +50%
    
    # Partial close percentages
    PARTIAL_CLOSE_1 = 0.50  # Đóng 50% tại level 1
    PARTIAL_CLOSE_2 = 0.50  # Đóng 50% còn lại tại level 2
    
    # Break-even settings
    BREAKEVEN_TRIGGER = 0.02  # Kích hoạt BE khi lời 2%
    BREAKEVEN_OFFSET = 0.001  # Offset nhỏ trên/dưới entry


class PositionInfo:
    """Thông tin vị thế đang quản lý"""
    
    def __init__(self, ticket, symbol, order_type, volume, entry_price, current_sl, current_tp, magic):
        self.ticket = ticket
        self.symbol = symbol
        self.order_type = order_type  # mt5.ORDER_TYPE_BUY or SELL
        self.volume = volume
        self.entry_price = entry_price
        self.current_sl = current_sl
        self.current_tp = current_tp
        self.magic = magic
        
        # Tracking
        self.highest_price = entry_price  # Đỉnh cao nhất (cho BUY)
        self.lowest_price = entry_price   # Đáy thấp nhất (cho SELL)
        self.partial_closes = 0  # Số lần đã chốt lời từng phần
        self.at_breakeven = False  # Đã dời SL về breakeven chưa
        self.last_atr_sl = None  # SL theo ATR gần nhất


class TrailingManager:
    """
    Quản lý Trailing SL/TP thông minh cho tất cả vị thế.
    """
    
    def __init__(self, symbol="XAUUSD"):
        self.symbol = symbol
        self.config = TrailingConfig()
        self.managed_positions = {}  # ticket -> PositionInfo
        self.pip = 0.1  # 1 pip XAUUSD = 0.1 USD
        
    def get_current_positions(self):
        """Lấy tất cả vị thế đang mở của symbol"""
        positions = mt5.positions_get(symbol=self.symbol)
        return positions if positions else []
    
    def sync_positions(self):
        """
        Đồng bộ vị thế từ MT5 với managed_positions.
        Thêm vị thế mới, xóa vị thế đã đóng.
        """
        mt5_positions = self.get_current_positions()
        mt5_tickets = set()
        
        for pos in mt5_positions:
            mt5_tickets.add(pos.ticket)
            
            if pos.ticket not in self.managed_positions:
                # Vị thế mới - thêm vào quản lý
                self.managed_positions[pos.ticket] = PositionInfo(
                    ticket=pos.ticket,
                    symbol=pos.symbol,
                    order_type=pos.type,
                    volume=pos.volume,
                    entry_price=pos.price_open,
                    current_sl=pos.sl,
                    current_tp=pos.tp,
                    magic=pos.magic
                )
                print(f"[Trailing] Thêm vị thế #{pos.ticket} vào quản lý")
            else:
                # Cập nhật volume (có thể đã partial close)
                self.managed_positions[pos.ticket].volume = pos.volume
                self.managed_positions[pos.ticket].current_sl = pos.sl
                self.managed_positions[pos.ticket].current_tp = pos.tp
        
        # Xóa vị thế đã đóng
        closed_tickets = [t for t in self.managed_positions if t not in mt5_tickets]
        for ticket in closed_tickets:
            del self.managed_positions[ticket]
            print(f"[Trailing] Vị thế #{ticket} đã đóng - xóa khỏi quản lý")
    
    def get_market_data(self, timeframe=mt5.TIMEFRAME_M15, count=100):
        """Lấy dữ liệu thị trường để tính ATR, MA"""
        rates = mt5.copy_rates_from_pos(self.symbol, timeframe, 0, count)
        if rates is None or len(rates) == 0:
            return None, None, None, None
        
        opens = [r['open'] for r in rates]
        highs = [r['high'] for r in rates]
        lows = [r['low'] for r in rates]
        closes = [r['close'] for r in rates]
        
        return opens, highs, lows, closes
    
    def calculate_new_sl(self, position, current_price, atr_value, ma_value, reversal_signal):
        """
        Tính SL mới dựa trên nhiều phương pháp, chọn SL tốt nhất.
        
        Returns:
            new_sl: SL mới (hoặc None nếu không cần thay đổi)
        """
        info = position
        is_buy = info.order_type == mt5.ORDER_TYPE_BUY
        
        # Cập nhật đỉnh/đáy
        if is_buy:
            info.highest_price = max(info.highest_price, current_price)
        else:
            info.lowest_price = min(info.lowest_price, current_price)
        
        # Tính profit %
        if is_buy:
            profit_pct = (current_price - info.entry_price) / info.entry_price
        else:
            profit_pct = (info.entry_price - current_price) / info.entry_price
        
        # ========== 1. BREAKEVEN CHECK ==========
        if not info.at_breakeven and profit_pct >= self.config.BREAKEVEN_TRIGGER:
            if is_buy:
                be_sl = info.entry_price + self.config.BREAKEVEN_OFFSET * info.entry_price
            else:
                be_sl = info.entry_price - self.config.BREAKEVEN_OFFSET * info.entry_price
            
            # Chỉ dời nếu SL mới tốt hơn
            if self._is_better_sl(be_sl, info.current_sl, is_buy):
                info.at_breakeven = True
                print(f"[Trailing] #{info.ticket} → BREAKEVEN @ {be_sl:.2f}")
                return be_sl
        
        # ========== 2. STEP TRAILING (2%) ==========
        step_sl = None
        if is_buy:
            # Dời SL lên mỗi 2% từ SL hiện tại
            step_threshold = info.current_sl * (1 + self.config.STEP_PERCENT)
            if current_price >= step_threshold * (1 + self.config.STEP_PERCENT):
                step_sl = info.current_sl * (1 + self.config.STEP_PERCENT)
        else:
            step_threshold = info.current_sl * (1 - self.config.STEP_PERCENT)
            if current_price <= step_threshold * (1 - self.config.STEP_PERCENT):
                step_sl = info.current_sl * (1 - self.config.STEP_PERCENT)
        
        # ========== 3. ATR TRAILING ==========
        atr_sl = None
        if atr_value and atr_value > 0:
            if is_buy:
                # SL = Đỉnh cao nhất - ATR × multiplier
                atr_sl = info.highest_price - atr_value * self.config.ATR_MULTIPLIER
            else:
                # SL = Đáy thấp nhất + ATR × multiplier
                atr_sl = info.lowest_price + atr_value * self.config.ATR_MULTIPLIER
        
        # ========== 4. CHANDELIER EXIT (3×ATR) ==========
        chandelier_sl = None
        if atr_value and atr_value > 0:
            if is_buy:
                chandelier_sl = info.highest_price - atr_value * self.config.CHANDELIER_MULTIPLIER
            else:
                chandelier_sl = info.lowest_price + atr_value * self.config.CHANDELIER_MULTIPLIER
        
        # ========== 5. MA TRAILING ==========
        ma_sl = None
        if ma_value:
            buffer = self.config.MA_BUFFER_PIPS * self.pip
            if is_buy and current_price > ma_value:
                ma_sl = ma_value - buffer
            elif not is_buy and current_price < ma_value:
                ma_sl = ma_value + buffer
        
        # ========== 6. CANDLE REVERSAL SIGNAL ==========
        # Nếu có tín hiệu đảo chiều, tighten SL
        reversal_sl = None
        if reversal_signal:
            if is_buy and reversal_signal == "bearish_reversal":
                # Tighten SL khi có tín hiệu đảo chiều giảm
                reversal_sl = current_price - 3 * self.pip  # SL sát 3 pips
                print(f"[Trailing] #{info.ticket} BEARISH REVERSAL detected! Tighten SL")
            elif not is_buy and reversal_signal == "bullish_reversal":
                reversal_sl = current_price + 3 * self.pip
                print(f"[Trailing] #{info.ticket} BULLISH REVERSAL detected! Tighten SL")
        
        # ========== CHỌN SL TỐT NHẤT ==========
        # Ưu tiên: SL cao nhất (cho BUY) hoặc thấp nhất (cho SELL) để bảo vệ lợi nhuận
        # Nhưng cũng không quá sát để tránh bị quét
        
        candidates = []
        if step_sl:
            candidates.append(("STEP", step_sl))
        if atr_sl:
            candidates.append(("ATR", atr_sl))
        if chandelier_sl:
            candidates.append(("CHANDELIER", chandelier_sl))
        if ma_sl:
            candidates.append(("MA", ma_sl))
        if reversal_sl:
            candidates.append(("REVERSAL", reversal_sl))
        
        if not candidates:
            return None
        
        # Chọn SL tốt nhất (cao nhất cho BUY, thấp nhất cho SELL)
        # Nhưng phải tốt hơn SL hiện tại
        best_sl = None
        best_method = None
        
        for method, sl in candidates:
            if self._is_better_sl(sl, info.current_sl, is_buy):
                if best_sl is None or self._is_better_sl(sl, best_sl, is_buy):
                    # Đảm bảo SL không quá sát giá hiện tại (tối thiểu 2 pips)
                    min_distance = 2 * self.pip
                    if is_buy and current_price - sl >= min_distance:
                        best_sl = sl
                        best_method = method
                    elif not is_buy and sl - current_price >= min_distance:
                        best_sl = sl
                        best_method = method
        
        if best_sl and best_method:
            print(f"[Trailing] #{info.ticket} SL updated by {best_method}: {info.current_sl:.2f} → {best_sl:.2f}")
        
        return best_sl
    
    def _is_better_sl(self, new_sl, current_sl, is_buy):
        """Kiểm tra SL mới có tốt hơn SL hiện tại không"""
        if current_sl == 0:
            return True
        if is_buy:
            return new_sl > current_sl  # BUY: SL cao hơn = tốt hơn
        else:
            return new_sl < current_sl  # SELL: SL thấp hơn = tốt hơn
    
    def check_partial_close(self, position, current_price):
        """
        Kiểm tra và thực hiện chốt lời từng phần.
        
        Levels:
        - Level 1: +5% → đóng 50%
        - Level 2: +10% → đóng 50% còn lại
        - Level 3: +50% → đóng hết
        
        Returns:
            (should_close, close_volume, close_reason)
        """
        info = position
        is_buy = info.order_type == mt5.ORDER_TYPE_BUY
        
        # Tính profit %
        if is_buy:
            profit_pct = (current_price - info.entry_price) / info.entry_price
        else:
            profit_pct = (info.entry_price - current_price) / info.entry_price
        
        # Level 3: +50% → đóng hết
        if profit_pct >= self.config.TP_LEVEL_3:
            return True, info.volume, f"TP Level 3 (+{profit_pct*100:.1f}%)"
        
        # Level 2: +10% → đóng 50% còn lại (nếu đã qua level 1)
        if profit_pct >= self.config.TP_LEVEL_2 and info.partial_closes == 1:
            close_vol = round(info.volume * self.config.PARTIAL_CLOSE_2, 2)
            close_vol = max(0.01, close_vol)  # Minimum lot
            return True, close_vol, f"TP Level 2 (+{profit_pct*100:.1f}%)"
        
        # Level 1: +5% → đóng 50%
        if profit_pct >= self.config.TP_LEVEL_1 and info.partial_closes == 0:
            close_vol = round(info.volume * self.config.PARTIAL_CLOSE_1, 2)
            close_vol = max(0.01, close_vol)
            info.partial_closes = 1
            return True, close_vol, f"TP Level 1 (+{profit_pct*100:.1f}%)"
        
        return False, 0, None
    
    def execute_partial_close(self, position, close_volume, reason):
        """Thực hiện đóng một phần vị thế"""
        info = position
        is_buy = info.order_type == mt5.ORDER_TYPE_BUY
        
        tick = mt5.symbol_info_tick(self.symbol)
        if tick is None:
            print(f"[Trailing] Không lấy được giá để đóng #{info.ticket}")
            return False
        
        price = tick.bid if is_buy else tick.ask
        order_type = mt5.ORDER_TYPE_SELL if is_buy else mt5.ORDER_TYPE_BUY
        
        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": self.symbol,
            "volume": close_volume,
            "type": order_type,
            "position": info.ticket,
            "price": price,
            "deviation": 20,
            "magic": info.magic,
            "comment": f"Partial close: {reason}",
            "type_filling": mt5.ORDER_FILLING_IOC,
        }
        
        result = mt5.order_send(request)
        if result and result.retcode == mt5.TRADE_RETCODE_DONE:
            print(f"[Trailing] ✅ Đóng {close_volume} lots #{info.ticket}: {reason}")
            info.partial_closes += 1
            return True
        else:
            error = result.comment if result else "Unknown error"
            print(f"[Trailing] ❌ Lỗi đóng #{info.ticket}: {error}")
            return False
    
    def modify_sl(self, position, new_sl):
        """Cập nhật SL cho vị thế"""
        info = position
        
        request = {
            "action": mt5.TRADE_ACTION_SLTP,
            "symbol": self.symbol,
            "position": info.ticket,
            "sl": round(new_sl, 2),
            "tp": info.current_tp,
            "magic": info.magic,
        }
        
        result = mt5.order_send(request)
        if result and result.retcode == mt5.TRADE_RETCODE_DONE:
            info.current_sl = new_sl
            return True
        else:
            error = result.comment if result else "Unknown error"
            print(f"[Trailing] ❌ Lỗi modify SL #{info.ticket}: {error}")
            return False
    
    def update_all_positions(self):
        """
        Hàm chính: Cập nhật trailing SL/TP cho tất cả vị thế.
        Gọi hàm này mỗi khi có nến mới hoặc định kỳ.
        """
        # Đồng bộ vị thế
        self.sync_positions()
        
        if not self.managed_positions:
            return
        
        # Lấy dữ liệu thị trường
        opens, highs, lows, closes = self.get_market_data(mt5.TIMEFRAME_M15, 100)
        if closes is None:
            print("[Trailing] Không lấy được dữ liệu thị trường")
            return
        
        # Tính indicators
        atr_value = calculate_atr(highs, lows, closes, self.config.ATR_PERIOD)
        ma_value = calculate_sma(closes, self.config.MA_PERIOD)
        reversal_signal = detect_reversal_candle(opens, highs, lows, closes)
        
        current_price = closes[-1]
        
        print(f"\n[Trailing] === UPDATE @ {current_price:.2f} | ATR={atr_value:.2f if atr_value else 0} | MA50={ma_value:.2f if ma_value else 0} ===")
        
        for ticket, position in list(self.managed_positions.items()):
            # 1. Kiểm tra chốt lời từng phần
            should_close, close_vol, reason = self.check_partial_close(position, current_price)
            if should_close and close_vol > 0:
                self.execute_partial_close(position, close_vol, reason)
            
            # 2. Tính và cập nhật SL mới
            new_sl = self.calculate_new_sl(position, current_price, atr_value, ma_value, reversal_signal)
            if new_sl:
                self.modify_sl(position, new_sl)
    
    def get_status(self):
        """Trả về trạng thái hiện tại của tất cả vị thế đang quản lý"""
        status = []
        for ticket, info in self.managed_positions.items():
            profit_pct = 0
            tick = mt5.symbol_info_tick(self.symbol)
            if tick:
                if info.order_type == mt5.ORDER_TYPE_BUY:
                    profit_pct = (tick.bid - info.entry_price) / info.entry_price * 100
                else:
                    profit_pct = (info.entry_price - tick.ask) / info.entry_price * 100
            
            status.append({
                "ticket": ticket,
                "type": "BUY" if info.order_type == mt5.ORDER_TYPE_BUY else "SELL",
                "volume": info.volume,
                "entry": info.entry_price,
                "sl": info.current_sl,
                "tp": info.current_tp,
                "profit_pct": profit_pct,
                "partial_closes": info.partial_closes,
                "at_breakeven": info.at_breakeven,
                "highest": info.highest_price,
                "lowest": info.lowest_price,
            })
        return status


# Global instance
_trailing_manager = None

def get_trailing_manager(symbol="XAUUSD"):
    """Lấy hoặc tạo TrailingManager singleton"""
    global _trailing_manager
    if _trailing_manager is None:
        _trailing_manager = TrailingManager(symbol)
    return _trailing_manager

