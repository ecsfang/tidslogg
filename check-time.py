import sys
from datetime import datetime, timedelta

def check_missing(file_path):
    swe_days = ["mån", "tis", "ons", "tor", "fre"]
    last_month = None
    today = datetime.now().date()
    
    try:
        with open(file_path, 'r') as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                
                parts = line.replace('\t', ',').split(',')
                if len(parts) < 11:
                    continue
                
                try:
                    # Tolka basdatumet (måndagen i raden) och gör det till ett date-objekt
                    base_date = datetime.strptime(parts[0], '%Y-%m-%d').date()
                except ValueError:
                    continue
                
                for i in range(5):
                    current_date = base_date + timedelta(days=i)
                    
                    # Skippa om dagen ligger i framtiden
                    if current_date > today:
                        break # Eftersom nästa dag i raden också kommer vara i framtiden
                        
                    start_time = parts[1 + (i * 2)].strip()
                    
                    if start_time == "00:00":
                        # Kolla om vi har bytt månad sedan förra utskriften
                        current_month = current_date.month
                        if last_month is not None and current_month != last_month:
                            print("---------------------------------")
                        
                        date_str = current_date.strftime('%Y-%m-%d')
                        day_name = swe_days[i]
                        print(f"{date_str} ({day_name}) saknas!")
                        
                        last_month = current_month

    except FileNotFoundError:
        print(f"Fel: Hittade inte filen '{file_path}'")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Användning: python3 check-missing.py <textfil>")
    else:
        check_missing(sys.argv[1])

