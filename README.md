# Moes ZWV-YC Water Valve — Fixing the Hardcoded Auto-Off Timer

**Affected devices:** Moes ZWV-YC · modelID `TS0049` · manufacturerName `_TZ3000_cjfmu5he`

The valve has a hardcoded auto-off timer (default 10 minutes) that cannot be changed through
zigbee2mqtt, Home Assistant, or the deCONZ REST API. These tools do not expose the Tuya
proprietary ZCL cluster (`0xE001`) where the timer lives. Standard approaches like sending
`on_time` via the On/Off cluster are silently ignored by the firmware.

This guide shows how to send a raw ZCL command directly to the valve using Python and a
ConBee II or III Zigbee coordinator. **The timer value persists on the device after re-pairing,
so you only need to do this once.**

---

## How It Works

The timer is controlled by a raw ZCL command on cluster `0xE001` (Tuya proprietary):

| Byte | Value  | Meaning                              |
|------|--------|--------------------------------------|
| 0    | `0x11` | Frame control (cluster-specific, disable default response) |
| 1    | `0x01` | Sequence number (arbitrary)          |
| 2    | `0xFE` | Command ID (Tuya timer)              |
| 3    | `0x0B` | Sub-command (set timer value)        |
| 4–7  | `UInt32BE(seconds)` | Duration in seconds, big-endian |

For 3 hours (10 800 seconds = `0x00002A30`):
```
11 01 FE 0B 00 00 2A 30
```

---

## Prerequisites

- **Zigbee coordinator:** ConBee II or ConBee III USB stick
- **OS:** Linux (Debian, Ubuntu, or similar)
- **Python:** 3.9 or later
- **The valve already paired** to your ConBee's Zigbee network
  (see [Pairing the valve](#pairing-the-valve) if not)

---

## Step 1 — Pair the Valve

> Skip this step if the valve is already paired to your ConBee.

You need the valve on the ConBee's Zigbee network before you can send it commands.
The easiest way is via deCONZ/Phoscon:

1. Install deCONZ — follow the [official installation guide](https://phoscon.de/en/conbee2/install)
2. Open the Phoscon web UI at `http://localhost`
3. Go to **Menu → Gateway → Advanced → Add devices**
4. Put the valve in pairing mode: hold the button for **5 seconds** until the LED blinks rapidly
5. Wait for it to appear in Phoscon

> **Tip:** If the valve doesn't join within the first minute, try the button hold again —
> it sometimes takes a second attempt. Using a 3-minute join window is more reliable than
> the default 60-second one.

Once paired, proceed to the next step.

---

## Step 2 — Find the Device NWK Address

The script needs the valve's short Zigbee network address (NWK). Find it with either method:

### Method A — deCONZ database (recommended)

```bash
sqlite3 ~/.local/share/dresden-elektronik/deCONZ/zll.db \
  "SELECT mac, nwk, printf('0x%04X', nwk) FROM devices WHERE nwk != 0;"
```

Example output:
```
a4:c1:38:31:0d:ec:f6:3c|12778|0x31EA
```

The last column is the hex NWK address you need. Tuya valve MACs always start with
`a4:c1:38`, which helps identify them. Note that deCONZ retains entries for devices
that have left the network, so you may see old entries alongside current ones.

### Method B — Phoscon web UI

Open `http://localhost`, click the valve device, and check the **Zigbee info** section —
the NWK address is listed there.

---

## Step 3 — Install zigpy-deconz

```bash
python3 -m venv ~/zigpy-env
~/zigpy-env/bin/pip install zigpy-deconz
```

---

## Step 4 — Stop deCONZ

The script talks directly to the ConBee serial port, so deCONZ must be stopped first:

```bash
sudo systemctl stop deconz
```

---

## Step 5 — Set the Timer

Download [`valve_control.py`](./valve_control.py) from this repo, then run:

```bash
# Replace 0x31EA with your device's NWK address from Step 2
sudo ~/zigpy-env/bin/python3 valve_control.py --nwk 0x31EA timer 10800
```

> **sudo is required** unless you have added yourself to the `dialout` group
> (`sudo usermod -aG dialout $USER`, then log out and back in).

If only one device is paired to your ConBee, the NWK address is detected automatically:

```bash
sudo ~/zigpy-env/bin/python3 valve_control.py timer 10800
```

To list all paired devices and their NWK addresses:

```bash
sudo ~/zigpy-env/bin/python3 valve_control.py --list
```

### Common timer values

| Duration | Seconds |
|----------|---------|
| 30 min   | 1 800   |
| 1 hour   | 3 600   |
| 2 hours  | 7 200   |
| **3 hours**  | **10 800** |
| 6 hours  | 21 600  |
| 8 hours  | 28 800  |
| 12 hours | 43 200  |
| 24 hours | 86 400  |

---

## Step 6 — Verify

**Before restarting deCONZ**, do a quick on/off test to confirm the valve is responding:

```bash
sudo ~/zigpy-env/bin/python3 valve_control.py --nwk 0x31EA on
# listen for the valve to click open, then:
sudo ~/zigpy-env/bin/python3 valve_control.py --nwk 0x31EA off
```

To confirm the timer itself, turn the valve on and time it — it should auto-off after
the duration you set.

---

## Step 7 — Restart deCONZ

```bash
sudo systemctl start deconz
```

Your normal Home Assistant / Phoscon setup resumes. The timer change is permanent on the
device — you do not need to repeat this unless you want to change the value again.

---

## Multiple Valves

To process several valves in sequence, repeat steps 1–7 for each one. A few practical notes:

- Pair and configure **one valve at a time** — pair, set timer, test on/off, restart deCONZ, then move to the next
- Use `--list` after each pairing to identify the new device's NWK address (new entries appear at the bottom; Tuya MACs start with `a4:c1:38`)
- Once you have the NWK, you can set the timer and test without re-opening deCONZ between commands — just keep deCONZ stopped for the whole set/test sequence and restart it once at the end

---

## Re-pairing Back to Home Assistant / zigbee2mqtt

Once the timer is set, the valve can be moved back to your normal Zigbee setup:

1. Factory reset the valve (hold the button ~10 seconds until the LED pattern changes)
2. Re-pair it to your HA coordinator as normal
3. **The 3-hour timer setting survives the factory reset** — it is stored in the device firmware, not the coordinator

---

## Troubleshooting

**`Permission denied` on `/dev/ttyUSB0`**
Run with `sudo`, or add yourself to the dialout group and re-login:
```bash
sudo usermod -aG dialout $USER
```

**ConBee on a different port**
Use `--port /dev/ttyACM0` (or whatever `ls /dev/tty*` shows after plugging in the ConBee).

**`Could not auto-detect device NWK`**
The database has more than one device entry. deCONZ retains records for devices that
have left the network, so old entries accumulate. Run `--list` to see all entries,
identify your valve by its `a4:c1:38` MAC prefix, and pass its address with `--nwk`.

**Valve doesn't respond**
Make sure deCONZ is fully stopped (`systemctl status deconz`) before running the script —
both cannot hold the serial port at the same time.
