import MetaTrader5 as mt5
from indicators import calculate_atr

# Global TradeManager instance
_trade_manager = None

def process_trade(symbol, signal):
    """
    Process trading signal and execute trades if conditions are met.
    Returns True if a trade was executed, False otherwise.
    """
    global _trade_manager
    
    # Initialize TradeManager if not already done
    if _trade_manager is None:
        account_info = mt5.account_info()
        if account_info is None:
            print("Failed to get account info")
            return False
        _trade_manager = TradeManager(account_info.balance)
        _trade_manager.symbol = symbol
    
    # Check signal scores and execute trades
    # Ngưỡng điểm cơ bản để vào lệnh
    # Điều chỉnh theo mức độ chặt chẽ mong muốn:
    # - 10: dễ vào lệnh (1-2 factor)
    # - 20: trung bình (2-3 factor)
    # - 30: chặt (3-4 factor)
    # - 50: rất chặt (cần nhiều factor)
    BASE_SCORE = 35
    
    if signal.buy_score >= BASE_SCORE and signal.buy_score >= signal.sell_score:
        print("Signal to BUY detected. Opening buy cluster...")
        _trade_manager.open_buy_cluster(None)
        return True  # Đã vào lệnh -> reset điểm
    elif signal.sell_score >= BASE_SCORE and signal.sell_score > signal.buy_score:
        print("Signal to SELL detected. Opening sell cluster...")
        _trade_manager.open_sell_cluster(None)
        return True  # Đã vào lệnh -> reset điểm
    
    return False  # Chưa vào lệnh -> tiếp tục tích lũy


class TradeManager:
    """
    Handles opening clusters of orders (ET1-ET4) for buy or sell, with fixed risk 1% NAV.
    SL/TP động dựa trên ATR để thích ứng với biến động thị trường.
    """
    def __init__(self, initial_nav):
        self.initial_nav = initial_nav
        self.symbol = "XAUUSD"
        # ====== CẤU HÌNH LOT SIZE ======
        # Tính lot theo % NAV (1% = 0.01)
        self.use_fixed_lot = False  # False = tính theo % NAV
        self.fixed_lot = 0.01       # Không dùng
        self.risk_percent = 0.01    # 1% NAV mỗi cluster (4 lệnh ET1-ET4)
        
        # ====== CẤU HÌNH ATR-BASED SL/TP ======
        self.use_atr_sl = True  # True = dùng ATR để tính SL
        self.atr_period = 14
        self.atr_sl_multiplier = 1.5  # SL = ATR × 1.5
        self.pip = 0.1  # 1 pip XAUUSD = 0.1 USD
        
        # ====== MAGIC NUMBERS ======
        self.magic_base = 1001  # ET1=1001, ET2=1002, ET3=1003, ET4=1004
    
    def get_atr_value(self, timeframe=mt5.TIMEFRAME_M15, count=50):
        """Lấy giá trị ATR hiện tại"""
        rates = mt5.copy_rates_from_pos(self.symbol, timeframe, 0, count)
        if rates is None or len(rates) < self.atr_period + 1:
            return None
        
        highs = [r['high'] for r in rates]
        lows = [r['low'] for r in rates]
        closes = [r['close'] for r in rates]
        
        return calculate_atr(highs, lows, closes, self.atr_period)
        
    def calculate_lots(self):
        """
        Tính lot size.
        Phân bổ: ET1=20%, ET2=20%, ET3=40%, ET4=20%
        """
        symbol_info = mt5.symbol_info(self.symbol)
        if symbol_info is None:
            return 0.01, 0.01, 0.02, 0.01  # Default lots
        
        min_lot = symbol_info.volume_min  # Lot tối thiểu của broker (thường 0.01)
        lot_step = symbol_info.volume_step
        
        if self.use_fixed_lot:
            # Dùng lot cố định
            total_lots = self.fixed_lot * 5  # Tổng 5 phần (20+20+40+20 = 100%)
        else:
            # Tính lot dựa trên % NAV
            # Với XAUUSD: 1 lot = 100 oz, 1 pip = $10 per lot
            risk_amount = self.initial_nav * self.risk_percent
            
            # Dùng ATR để tính SL trung bình thực tế
            atr = self.get_atr_value()
            if atr and self.use_atr_sl:
                avg_sl_usd = atr * self.atr_sl_multiplier  # SL tính bằng USD
                avg_sl_pips = avg_sl_usd / self.pip  # Chuyển sang pips
            else:
                avg_sl_pips = 10  # Default 10 pip SL
            
            pip_value_per_lot = 10  # $10 per pip per lot cho XAUUSD
            total_lots = risk_amount / (avg_sl_pips * pip_value_per_lot)
        
        # Phân bổ lots: 20%, 20%, 40%, 20%
        lots1 = max(min_lot, round(total_lots * 0.2 / lot_step) * lot_step)
        lots2 = max(min_lot, round(total_lots * 0.2 / lot_step) * lot_step)
        lots3 = max(min_lot, round(total_lots * 0.4 / lot_step) * lot_step)
        lots4 = max(min_lot, round(total_lots * 0.2 / lot_step) * lot_step)
        
        total = lots1 + lots2 + lots3 + lots4
        print(f"Lots: ET1={lots1}, ET2={lots2}, ET3={lots3}, ET4={lots4} | Tổng={total} lots")
        return lots1, lots2, lots3, lots4
    
    def calculate_atr_based_sl_tp(self, price, is_buy=True):
        """
        Tính SL/TP dựa trên ATR.
        
        SL: ATR × 1.5 (đủ rộng để tránh nhiễu)
        TP: Không đặt cố định - trailing manager sẽ quản lý
        
        Returns:
            (sl1, sl2, sl3, sl4) - 4 mức SL cho 4 entry
        """
        atr = self.get_atr_value()
        
        if atr is None or atr == 0:
            # Fallback về SL cố định nếu không có ATR
            print("[WARNING] ATR not available, using fixed SL")
            if is_buy:
                return (
                    round(price - 9 * self.pip, 2),
                    round(price - 10 * self.pip, 2),
                    round(price - 11 * self.pip, 2),
                    round(price - 12 * self.pip, 2)
                )
            else:
                return (
                    round(price + 9 * self.pip, 2),
                    round(price + 10 * self.pip, 2),
                    round(price + 11 * self.pip, 2),
                    round(price + 12 * self.pip, 2)
                )
        
        # SL dựa trên ATR với các hệ số khác nhau cho mỗi entry
        # ET1: Aggressive (ATR × 1.2) - SL sát hơn
        # ET2: Standard (ATR × 1.5)
        # ET3: Conservative (ATR × 1.8) - SL rộng hơn
        # ET4: Wide (ATR × 2.0) - SL rộng nhất để runner
        
        atr_multipliers = [1.2, 1.5, 1.8, 2.0]
        
        if is_buy:
            sl1 = round(price - atr * atr_multipliers[0], 2)
            sl2 = round(price - atr * atr_multipliers[1], 2)
            sl3 = round(price - atr * atr_multipliers[2], 2)
            sl4 = round(price - atr * atr_multipliers[3], 2)
        else:
            sl1 = round(price + atr * atr_multipliers[0], 2)
            sl2 = round(price + atr * atr_multipliers[1], 2)
            sl3 = round(price + atr * atr_multipliers[2], 2)
            sl4 = round(price + atr * atr_multipliers[3], 2)
        
        print(f"ATR={atr:.2f} | SL: {sl1}, {sl2}, {sl3}, {sl4}")
        return sl1, sl2, sl3, sl4

    def open_buy_cluster(self, last_bar):
        """
        Open a buy cluster (ET1-ET4) using 1% of initial NAV.
        SL dựa trên ATR để thích ứng với biến động thị trường.
        TP không đặt cố định - trailing manager sẽ quản lý chốt lời từng phần.
        """
        tick = mt5.symbol_info_tick(self.symbol)
        if tick is None:
            print("Failed to get symbol tick info for buy")
            return
        
        price = tick.ask
        lots1, lots2, lots3, lots4 = self.calculate_lots()
        
        # SL dựa trên ATR
        sl1, sl2, sl3, sl4 = self.calculate_atr_based_sl_tp(price, is_buy=True)
        
        # TP không đặt (0) - trailing manager sẽ quản lý
        # Trailing manager sẽ chốt lời từng phần: 50% @ +5%, 50% @ +10%, còn lại @ +50%
        tp1 = 0  # No fixed TP - managed by trailing
        tp2 = 0
        tp3 = 0
        tp4 = 0
        
        print(f"BUY @ {price:.2f}")
        print(f"  SL: ET1={sl1}, ET2={sl2}, ET3={sl3}, ET4={sl4}")
        print(f"  TP: Trailing Manager (chốt lời từng phần)")

        # Create order requests for each entry with unique magic numbers
        request1 = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": self.symbol,
            "volume": lots1,
            "type": mt5.ORDER_TYPE_BUY,
            "price": price,
            "sl": sl1,
            "tp": tp1,
            "deviation": 20,
            "magic": self.magic_base,  # 1001
            "comment": "ET1 BUY",
            "type_filling": mt5.ORDER_FILLING_IOC,
        }
        request2 = {**request1, "volume": lots2, "sl": sl2, "tp": tp2, "magic": self.magic_base + 1, "comment": "ET2 BUY"}
        request3 = {**request1, "volume": lots3, "sl": sl3, "tp": tp3, "magic": self.magic_base + 2, "comment": "ET3 BUY"}
        request4 = {**request1, "volume": lots4, "sl": sl4, "tp": tp4, "magic": self.magic_base + 3, "comment": "ET4 BUY"}

        # Send orders to MT5
        result1 = mt5.order_send(request1)
        result2 = mt5.order_send(request2)
        result3 = mt5.order_send(request3)
        result4 = mt5.order_send(request4)
        
        print(f"ET1: {result1.comment if result1 else 'Failed'}")
        print(f"ET2: {result2.comment if result2 else 'Failed'}")
        print(f"ET3: {result3.comment if result3 else 'Failed'}")
        print(f"ET4: {result4.comment if result4 else 'Failed'}")

    def open_sell_cluster(self, last_bar):
        """
        Open a sell cluster (ET1-ET4) using 1% of initial NAV.
        SL dựa trên ATR để thích ứng với biến động thị trường.
        """
        tick = mt5.symbol_info_tick(self.symbol)
        if tick is None:
            print("Failed to get symbol tick info for sell")
            return
        
        price = tick.bid
        lots1, lots2, lots3, lots4 = self.calculate_lots()
        
        # SL dựa trên ATR
        sl1, sl2, sl3, sl4 = self.calculate_atr_based_sl_tp(price, is_buy=False)
        
        # TP không đặt (0) - trailing manager sẽ quản lý
        tp1 = 0
        tp2 = 0
        tp3 = 0
        tp4 = 0
        
        print(f"SELL @ {price:.2f}")
        print(f"  SL: ET1={sl1}, ET2={sl2}, ET3={sl3}, ET4={sl4}")
        print(f"  TP: Trailing Manager (chốt lời từng phần)")

        request1 = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": self.symbol,
            "volume": lots1,
            "type": mt5.ORDER_TYPE_SELL,
            "price": price,
            "sl": sl1,
            "tp": tp1,
            "deviation": 20,
            "magic": self.magic_base,  # 1001
            "comment": "ET1 SELL",
            "type_filling": mt5.ORDER_FILLING_IOC,
        }
        request2 = {**request1, "volume": lots2, "sl": sl2, "tp": tp2, "magic": self.magic_base + 1, "comment": "ET2 SELL"}
        request3 = {**request1, "volume": lots3, "sl": sl3, "tp": tp3, "magic": self.magic_base + 2, "comment": "ET3 SELL"}
        request4 = {**request1, "volume": lots4, "sl": sl4, "tp": tp4, "magic": self.magic_base + 3, "comment": "ET4 SELL"}

        result1 = mt5.order_send(request1)
        result2 = mt5.order_send(request2)
        result3 = mt5.order_send(request3)
        result4 = mt5.order_send(request4)
        
        print(f"ET1: {result1.comment if result1 else 'Failed'}")
        print(f"ET2: {result2.comment if result2 else 'Failed'}")
        print(f"ET3: {result3.comment if result3 else 'Failed'}")
        print(f"ET4: {result4.comment if result4 else 'Failed'}")
