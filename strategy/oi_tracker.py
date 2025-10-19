import os
import sys
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import yaml
from logger import logger
import pandas as pd
from datetime import datetime, timedelta
import time

class OiTracker:
    def __init__(self, broker, config):
        # Assign config values as instance variables with 'strat_var_' prefix
        for k, v in config.items():
            setattr(self, f'strat_var_{k}', v)
        # External dependencies
        self.broker = broker
        self.broker.download_instruments()
        self.instruments = self.broker.instruments_df
        self.instruments['expiry'] = pd.to_datetime(self.instruments['expiry']).dt.date

        self.strike_difference = 50 # Assuming 50 for NIFTY
        self.oi_data = {}
        self._initialize_state()

    def _nifty_quote(self):
        symbol_code = "NSE:NIFTY 50"
        return self.broker.get_quote(symbol_code)

    def _initialize_state(self):
        self.strikes_to_track = []
        self.historical_oi = {}
        self.nifty_historical_data = {}


    def _get_strikes_to_track(self):
        current_price = self._nifty_quote()['NSE:NIFTY 50']['last_price']
        atm_strike = round(current_price / self.strike_difference) * self.strike_difference

        strikes = [
            atm_strike - 2 * self.strike_difference,
            atm_strike - 1 * self.strike_difference,
            atm_strike,
            atm_strike + 1 * self.strike_difference,
            atm_strike + 2 * self.strike_difference,
        ]
        return strikes

    def _get_instrument_token(self, strike, option_type):
        today = datetime.now().date()

        nifty_options = self.instruments[
            (self.instruments['name'] == 'NIFTY') &
            (self.instruments['instrument_type'] == option_type) &
            (self.instruments['strike'] == strike) &
            (self.instruments['expiry'] > today)
        ]

        if nifty_options.empty:
            return None, None

        closest_expiry_instrument = nifty_options.sort_values('expiry').iloc[0]
        return closest_expiry_instrument['instrument_token'], closest_expiry_instrument['tradingsymbol']

    def run(self):
        while True:
            self.strikes_to_track = self._get_strikes_to_track()
            now = datetime.now()
            self.update_oi_data(now)
            self.update_nifty_data(now)
            self.display_tables(now)
            time.sleep(60) # Update every minute

    def update_nifty_data(self, now):
        current_price = self._nifty_quote()['NSE:NIFTY 50']['last_price']
        self.nifty_historical_data[now] = current_price

    def update_oi_data(self, now):
        for strike in self.strikes_to_track:
            for option_type in ["CE", "PE"]:
                instrument_token, tradingsymbol = self._get_instrument_token(strike, option_type)
                if instrument_token:
                    quote = self.broker.get_quote(f"NFO:{tradingsymbol}")
                    current_oi = quote[f"NFO:{tradingsymbol}"]['oi']

                    if tradingsymbol not in self.historical_oi:
                        self.historical_oi[tradingsymbol] = {}
                    self.historical_oi[tradingsymbol][now] = current_oi

    def get_oi_change(self, tradingsymbol, minutes, now):
        past_time = now - timedelta(minutes=minutes)

        relevant_times = [t for t in self.historical_oi.get(tradingsymbol, {}) if t <= past_time]
        if not relevant_times:
            return "N/A", "N/A"

        closest_time = min(relevant_times, key=lambda t: abs(t - past_time))
        past_oi = self.historical_oi[tradingsymbol][closest_time]
        current_oi = self.historical_oi[tradingsymbol][now]

        change = current_oi - past_oi
        percentage_change = (change / past_oi) * 100 if past_oi != 0 else 0

        return f"{percentage_change:.2f}% ({change})", percentage_change

    def get_nifty_change(self, minutes, now):
        past_time = now - timedelta(minutes=minutes)

        relevant_times = [t for t in self.nifty_historical_data if t <= past_time]
        if not relevant_times:
            return "N/A", "N/A"

        closest_time = min(relevant_times, key=lambda t: abs(t - past_time))
        past_price = self.nifty_historical_data[closest_time]
        current_price = self.nifty_historical_data[now]

        change = current_price - past_price
        percentage_change = (change / past_price) * 100 if past_price != 0 else 0

        return f"{percentage_change:.2f}% ({change:.2f})", percentage_change


    def display_tables(self, now):
        call_colored_cells = 0
        put_colored_cells = 0

        def get_color(percentage_change, minutes, option_type):
            nonlocal call_colored_cells, put_colored_cells
            thresholds = {3: 10, 5: 12, 10: 15, 15: 20, 30: 30, 180: 100}
            if percentage_change > thresholds.get(minutes, 1000):
                if option_type == "CE":
                    call_colored_cells += 1
                else:
                    put_colored_cells += 1
                return '\033[91m' # Red
            return '\033[0m' # Reset

        # Call Options Table
        print("\n--- Call Options ---")
        headers = ["Strike", "Current OI", "3m", "5m", "10m", "15m", "30m", "3h"]
        call_table_data = []
        for strike in self.strikes_to_track:
            _, tradingsymbol = self._get_instrument_token(strike, "CE")
            if tradingsymbol:
                row = [strike]
                current_oi = self.historical_oi.get(tradingsymbol, {}).get(now, "N/A")
                row.append(current_oi)

                for minutes in [3, 5, 10, 15, 30, 180]:
                    change_str, percentage_change = self.get_oi_change(tradingsymbol, minutes, now)
                    if isinstance(percentage_change, (int, float)):
                        color = get_color(percentage_change, minutes, "CE")
                        row.append(f"{color}{change_str}{get_color(0,0, 'CE')}")
                    else:
                        row.append(change_str)
                call_table_data.append(row)
        print(pd.DataFrame(call_table_data, columns=headers).to_string(index=False))

        # Put Options Table
        print("\n--- Put Options ---")
        put_table_data = []
        for strike in self.strikes_to_track:
            _, tradingsymbol = self._get_instrument_token(strike, "PE")
            if tradingsymbol:
                row = [strike]
                current_oi = self.historical_oi.get(tradingsymbol, {}).get(now, "N/A")
                row.append(current_oi)

                for minutes in [3, 5, 10, 15, 30, 180]:
                    change_str, percentage_change = self.get_oi_change(tradingsymbol, minutes, now)
                    if isinstance(percentage_change, (int, float)):
                        color = get_color(percentage_change, minutes, "PE")
                        row.append(f"{color}{change_str}{get_color(0,0, 'PE')}")
                    else:
                        row.append(change_str)
                put_table_data.append(row)
        print(pd.DataFrame(put_table_data, columns=headers).to_string(index=False))

        # Nifty Table
        print("\n--- Nifty ---")
        nifty_headers = ["Current Price", "3m", "5m", "10m", "15m", "30m", "3h"]
        nifty_row = [self._nifty_quote()['NSE:NIFTY 50']['last_price']]
        for minutes in [3, 5, 10, 15, 30, 180]:
            change_str, _ = self.get_nifty_change(minutes, now)
            nifty_row.append(change_str)
        print(pd.DataFrame([nifty_row], columns=nifty_headers).to_string(index=False))

        total_cells = len(self.strikes_to_track) * 6
        if total_cells > 0:
            if (call_colored_cells / total_cells) > 0.3 or (put_colored_cells / total_cells) > 0.3:
                self.play_alert_sound()

    def play_alert_sound(self):
        try:
            import winsound
            winsound.Beep(1000, 500)  # Frequency 1000 Hz, duration 500 ms
        except ImportError:
            print("\a") # Fallback for non-Windows systems

if __name__ == "__main__":
    import time
    import yaml
    import sys
    import argparse
    from brokers.zerodha import ZerodhaBroker
    from logger import logger
    import warnings
    warnings.filterwarnings("ignore")

    import logging
    logger.setLevel(logging.INFO)

    config_file = os.path.join(os.path.dirname(__file__), "configs/oi_tracker.yml")
    with open(config_file, 'r') as f:
        config = yaml.safe_load(f)['default']

    if os.getenv("BROKER_TOTP_ENABLE") == "true":
        logger.info("Using TOTP login flow")
        broker = ZerodhaBroker(without_totp=False)
    else:
        logger.info("Using normal login flow")
        broker = ZerodhaBroker(without_totp=True)

    strategy = OiTracker(broker, config)
    strategy.run()
