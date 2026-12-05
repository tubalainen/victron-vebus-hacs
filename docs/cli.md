# Command line tool

[← Back to the README](../README.md) · [Documentation index](README.md)

Testing on the hardware without Home Assistant.

`tools/vebus_cli.py` uses the same protocol code without Home Assistant. Stop Home
Assistant first, because only one program can open the port.

```bash
pip install serialx
python tools/vebus_cli.py info    /dev/serial/by-id/usb-VictronEnergy_MK3-USB_Interface_XXXX-if00-port0
python tools/vebus_cli.py monitor /dev/serial/by-id/... --interval 2
python tools/vebus_cli.py sniff   /dev/serial/by-id/...      # print raw frames

# v0.2 controls (RAM only, lost when the device restarts):
python tools/vebus_cli.py set-setting /dev/serial/by-id/... 3 27.0 --yes   # float voltage
python tools/vebus_cli.py set-flag    /dev/serial/by-id/... weak-ac on --yes
python tools/vebus_cli.py force       /dev/serial/by-id/... absorption --yes

# Hold an ESS grid setpoint for 60 s (positive = import). Prints the assistant's
# setpoint and the AC input, AC output and battery power every 5 s. Nothing is
# written at the end unless --release is given (0 W makes the battery carry the
# whole load). --watch keeps reading without writing, to see what the assistant
# falls back to when the setpoint is no longer refreshed (hardware test H1).
python tools/vebus_cli.py ess-setpoint /dev/serial/by-id/... 300 --seconds 60 --yes
python tools/vebus_cli.py ess-setpoint /dev/serial/by-id/... 30 --seconds 30 --watch 300 --yes

# The assistant's flags can be written before the setpoint, and a hold (disable
# feed-in on, disable charge off) once at the end. Each line also shows the flags.
python tools/vebus_cli.py ess-setpoint /dev/serial/by-id/... 50 --disable-feed-in on --seconds 120 --yes
python tools/vebus_cli.py ess-setpoint /dev/serial/by-id/... 50 --disable-feed-in off --seconds 600 --then-hold --yes

# Read the ESS assistant without writing anything: its record (id and number of
# words), setpoint, flags and the powers, once or for a while.
python tools/vebus_cli.py ess-status /dev/serial/by-id/... --watch 300
```

The order in which to use these on a newly installed ESS assistant is in
[ESS hardware tests: the winter run](ess-winter-test.md).

Please include the `info` output when reporting issues for devices other than the
MultiPlus-II.
