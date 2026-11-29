#!/usr/bin/env bash
# Shows Raspberry Pi health: temperature, throttling, memory, CPU, SARAS status.
# Run any time:  ./scripts/pi_check.sh        (or: watch -n 5 ./scripts/pi_check.sh)

temp=$(cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null)
[ -n "$temp" ] && awk -v t="$temp" 'BEGIN{printf "CPU temperature : %.1f°C   (keep below 70°C; Pi slows itself at 80°C)\n", t/1000}'

if command -v vcgencmd >/dev/null; then
  t=$(vcgencmd get_throttled | cut -d= -f2)
  echo "Throttled flags : $t"
  (( t & 0x1 ))     && echo "  !! Under-voltage NOW - use the official 5V 3A USB-C power supply"
  (( t & 0x10000 )) && echo "  !  Under-voltage happened since boot (weak power supply/cable)"
  (( t & 0x4 ))     && echo "  !! CPU is being slowed down right now (too hot or low power)"
  (( t & 0x8 ))     && echo "  !! Soft temperature limit reached now"
  (( t & 0x40000 )) && echo "  !  Was slowed down since boot"
  (( t == 0 ))      && echo "  OK - no power or heat problems since boot"
  echo "CPU clock       : $(( $(vcgencmd measure_clock arm | cut -d= -f2) / 1000000 )) MHz"
fi
free -m | awk 'NR==2{printf "Memory          : %d MB used of %d MB (%d MB free)\n",$3,$2,$7}'
echo "CPU load (1/5/15 min, 4.0 = all cores busy): $(cut -d' ' -f1-3 /proc/loadavg)"
pid=$(pgrep -f "python[0-9.]* -m saras.main" | head -1)
if [ -n "$pid" ]; then
  echo "SARAS           : running (pid $pid) - $(ps -o %cpu=,rss= -p $pid | awk '{printf "%s%% CPU, %d MB RAM", $1, $2/1024}')"
else
  echo "SARAS           : not running"
fi
