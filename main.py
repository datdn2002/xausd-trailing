import time
import MetaTrader5 as mt5
from strategy import evaluate_signals, Signal
from trade import process_trade
from trailing_manager import get_trailing_manager

SYMBOL = "XAUUSD"
TIMEFRAME = mt5.TIMEFRAME_M15  # Khung 15 phút

# ========== CẤU HÌNH TRAILING ==========
TRAILING_UPDATE_INTERVAL = 30  # Cập nhật trailing mỗi 30 giây
ENABLE_TRAILING = True  # Bật/tắt trailing manager

# ========== KẾT NỐI ==========

if not mt5.initialize():
    print("Không thể kết nối MT5:", mt5.last_error())
    quit()
else:
    print("Đã kết nối MT5 thành công!")
    acc = mt5.account_info()
    print(f"Tài khoản: {acc.login} | Balance: {acc.balance}")

# ========== KHỞI TẠO TRAILING MANAGER ==========

trailing_manager = get_trailing_manager(SYMBOL) if ENABLE_TRAILING else None
if ENABLE_TRAILING:
    print("Trailing Manager đã khởi động!")
    print("  - Step Trailing: 2%")
    print("  - ATR Trailing: ATR(14) × 1.5")
    print("  - Chandelier Exit: 3×ATR")
    print("  - MA Trailing: MA50")
    print("  - Chốt lời: 50% @ +5%, 50% @ +10%, 100% @ +50%")

# ========== VÒNG LẶP ==========

last_candle = None
last_trailing_update = 0

# Điểm tích lũy - chỉ reset khi có quyết định mua/bán
accumulated_score = Signal()

while True:
    current_time = time.time()
    
    # ========== TRAILING UPDATE (mỗi 30 giây) ==========
    if ENABLE_TRAILING and trailing_manager:
        if current_time - last_trailing_update >= TRAILING_UPDATE_INTERVAL:
            trailing_manager.update_all_positions()
            last_trailing_update = current_time
    
    # ========== KIỂM TRA NẾN MỚI ==========
    rates = mt5.copy_rates_from_pos(SYMBOL, TIMEFRAME, 0, 2)
    if rates is None:
        time.sleep(1)
        continue

    candle_time = rates[-1]['time']

    if last_candle != candle_time:
        last_candle = candle_time
        print("\n" + "="*50)
        print("=== NẾN MỚI ĐÓNG ===")
        print("="*50)
        
        # Lấy dữ liệu các khung thời gian
        rates_m15 = mt5.copy_rates_from_pos(SYMBOL, mt5.TIMEFRAME_M15, 1, 100)
        rates_h4 = mt5.copy_rates_from_pos(SYMBOL, mt5.TIMEFRAME_H4, 1, 100)
        rates_h1 = mt5.copy_rates_from_pos(SYMBOL, mt5.TIMEFRAME_H1, 1, 150)
        rates_m30 = mt5.copy_rates_from_pos(SYMBOL, mt5.TIMEFRAME_M30, 1, 200)
        
        if rates_m15 is None or rates_h4 is None or rates_h1 is None or rates_m30 is None:
            print("Không lấy được dữ liệu nến")
            time.sleep(1)
            continue

        # Tính điểm nến hiện tại
        current_signal = evaluate_signals(SYMBOL, rates_m15, rates_h4, rates_h1, rates_m30)
        
        # Tích lũy điểm
        accumulated_score.buy_score += current_signal.buy_score
        accumulated_score.sell_score += current_signal.sell_score
        
        print(f"\nNến này: Buy +{current_signal.buy_score} | Sell +{current_signal.sell_score}")
        print(f"TÍCH LŨY: Buy = {accumulated_score.buy_score} | Sell = {accumulated_score.sell_score}")

        # Xử lý giao dịch - trả về True nếu có lệnh được mở
        trade_executed = process_trade(SYMBOL, accumulated_score)
        
        # Reset điểm nếu đã vào lệnh
        if trade_executed:
            print(">>> RESET ĐIỂM <<<")
            accumulated_score = Signal()
        
        # Cập nhật trailing ngay sau khi có nến mới (quan trọng!)
        if ENABLE_TRAILING and trailing_manager:
            print("\n--- Trailing Update (on candle close) ---")
            trailing_manager.update_all_positions()
            last_trailing_update = current_time
            
            # In trạng thái vị thế
            status = trailing_manager.get_status()
            if status:
                print("\n[Vị thế đang quản lý]:")
                for pos in status:
                    print(f"  #{pos['ticket']} {pos['type']} {pos['volume']} lots | Entry: {pos['entry']:.2f} | SL: {pos['sl']:.2f} | P/L: {pos['profit_pct']:.2f}% | BE: {'✓' if pos['at_breakeven'] else '✗'}")

    time.sleep(2)
