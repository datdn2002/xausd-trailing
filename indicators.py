def calculate_sma(prices, period):
    """
    Calculate Simple Moving Average.
    Returns the SMA value for the most recent period, or None if not enough data.
    """
    if prices is None or len(prices) < period:
        return None
    return sum(prices[-period:]) / period


def calculate_ema(prices, period):
    """
    Calculate Exponential Moving Average.
    Returns the EMA value for the most recent period, or None if not enough data.
    """
    if prices is None or len(prices) < period:
        return None
    
    multiplier = 2 / (period + 1)
    # Start with SMA for initial EMA
    ema = sum(prices[:period]) / period
    
    # Calculate EMA for remaining prices
    for price in prices[period:]:
        ema = (price - ema) * multiplier + ema
    
    return ema


def calculate_rsi(prices, period=14):
    """
    Calculate Relative Strength Index.
    Returns the RSI value (0-100), or None if not enough data.
    """
    if prices is None or len(prices) < period + 1:
        return None
    
    # Calculate price changes
    changes = [prices[i] - prices[i-1] for i in range(1, len(prices))]
    
    # Separate gains and losses
    gains = [max(0, change) for change in changes]
    losses = [max(0, -change) for change in changes]
    
    # Calculate initial average gain and loss
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    
    # Calculate smoothed averages for remaining periods
    for i in range(period, len(changes)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
    
    # Calculate RSI
    if avg_loss == 0:
        return 100
    
    rs = avg_gain / avg_loss
    rsi = 100 - (100 / (1 + rs))
    
    return rsi


def calculate_atr(highs, lows, closes, period=14):
    """
    Calculate Average True Range (ATR).
    ATR đo lường biến động thị trường, dùng cho trailing stop.
    
    Args:
        highs: list giá cao
        lows: list giá thấp
        closes: list giá đóng cửa
        period: chu kỳ ATR (mặc định 14)
    
    Returns:
        ATR value hoặc None nếu không đủ dữ liệu
    """
    if highs is None or lows is None or closes is None:
        return None
    if len(highs) < period + 1 or len(lows) < period + 1 or len(closes) < period + 1:
        return None
    
    # Tính True Range cho mỗi nến
    true_ranges = []
    for i in range(1, len(closes)):
        high_low = highs[i] - lows[i]
        high_prev_close = abs(highs[i] - closes[i - 1])
        low_prev_close = abs(lows[i] - closes[i - 1])
        tr = max(high_low, high_prev_close, low_prev_close)
        true_ranges.append(tr)
    
    if len(true_ranges) < period:
        return None
    
    # ATR ban đầu = SMA của True Range
    atr = sum(true_ranges[:period]) / period
    
    # Smoothed ATR (Wilder's smoothing)
    for i in range(period, len(true_ranges)):
        atr = (atr * (period - 1) + true_ranges[i]) / period
    
    return atr


def calculate_atr_array(highs, lows, closes, period=14):
    """
    Calculate ATR array for all periods.
    Trả về mảng ATR cho tất cả các nến.
    """
    if highs is None or lows is None or closes is None:
        return []
    if len(highs) < period + 1:
        return [None] * len(closes)
    
    length = len(closes)
    atr_array = [None] * length
    
    # Tính True Range
    true_ranges = [0]  # TR[0] không có
    for i in range(1, length):
        high_low = highs[i] - lows[i]
        high_prev_close = abs(highs[i] - closes[i - 1])
        low_prev_close = abs(lows[i] - closes[i - 1])
        tr = max(high_low, high_prev_close, low_prev_close)
        true_ranges.append(tr)
    
    # ATR ban đầu
    if len(true_ranges) >= period + 1:
        atr = sum(true_ranges[1:period + 1]) / period
        atr_array[period] = atr
        
        # Smoothed ATR
        for i in range(period + 1, length):
            atr = (atr * (period - 1) + true_ranges[i]) / period
            atr_array[i] = atr
    
    return atr_array


def detect_reversal_candle(opens, highs, lows, closes, index=-1):
    """
    Phát hiện mô hình nến đảo chiều (Doji, Pin Bar, Engulfing).
    
    Returns:
        "bullish_reversal" - tín hiệu đảo chiều tăng
        "bearish_reversal" - tín hiệu đảo chiều giảm
        None - không có tín hiệu
    """
    if len(closes) < 3:
        return None
    
    i = index if index >= 0 else len(closes) + index
    if i < 2:
        return None
    
    o = opens[i]
    h = highs[i]
    l = lows[i]
    c = closes[i]
    
    body = abs(c - o)
    range_candle = h - l
    upper_wick = h - max(o, c)
    lower_wick = min(o, c) - l
    
    # Tránh chia cho 0
    if range_candle == 0:
        return None
    
    # ===== DOJI =====
    # Thân rất nhỏ so với range
    is_doji = body < range_candle * 0.1
    
    # ===== PIN BAR (Hammer/Shooting Star) =====
    # Bullish Pin Bar (Hammer): lower wick dài, upper wick ngắn
    is_bullish_pin = (lower_wick > body * 2) and (upper_wick < body * 0.5) and (c > o)
    # Bearish Pin Bar (Shooting Star): upper wick dài, lower wick ngắn
    is_bearish_pin = (upper_wick > body * 2) and (lower_wick < body * 0.5) and (c < o)
    
    # ===== ENGULFING =====
    prev_o = opens[i - 1]
    prev_c = closes[i - 1]
    prev_body = abs(prev_c - prev_o)
    
    # Bullish Engulfing: nến trước đỏ, nến hiện tại xanh và bao trùm
    is_bullish_engulf = (prev_c < prev_o) and (c > o) and (o < prev_c) and (c > prev_o)
    # Bearish Engulfing: nến trước xanh, nến hiện tại đỏ và bao trùm
    is_bearish_engulf = (prev_c > prev_o) and (c < o) and (o > prev_c) and (c < prev_o)
    
    # Xác định xu hướng trước đó (3 nến)
    prev_trend = closes[i - 1] - closes[i - 3] if i >= 3 else 0
    
    # Trả về tín hiệu
    if prev_trend < 0:  # Đang downtrend
        if is_bullish_pin or is_bullish_engulf or (is_doji and lower_wick > upper_wick):
            return "bullish_reversal"
    
    if prev_trend > 0:  # Đang uptrend
        if is_bearish_pin or is_bearish_engulf or (is_doji and upper_wick > lower_wick):
            return "bearish_reversal"
    
    return None