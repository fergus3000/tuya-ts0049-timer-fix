#!/usr/bin/env python3
"""
Moes ZWV-YC water valve timer configuration tool.

Fixes the hardcoded auto-off timer on Moes ZWV-YC (modelID TS0049,
manufacturerName _TZ3000_cjfmu5he) Zigbee water valves by sending a raw ZCL
command directly to the device via a ConBee II/III coordinator.

The timer is stored in a Tuya proprietary ZCL cluster (0xE001) that is not
exposed by zigbee2mqtt or the deCONZ REST API. This script uses zigpy-deconz
to send a raw APS frame directly to the ConBee hardware.

Requirements:
    pip install zigpy-deconz
    deCONZ service must be STOPPED before running this script.
    Run with sudo, or add yourself to the dialout group.

Usage:
    python3 valve_control.py --nwk 0x31EA timer 10800   # set 3-hour auto-off
    python3 valve_control.py --nwk 0x31EA on
    python3 valve_control.py --nwk 0x31EA off
    python3 valve_control.py --list                      # show paired devices
"""

import argparse
import asyncio
import logging
import os
import sys

logging.basicConfig(level=logging.WARNING)

DEFAULT_PORT = "/dev/ttyUSB0"
_REAL_HOME   = os.path.expanduser(f"~{os.environ.get('SUDO_USER', '')}")
DEFAULT_DB   = os.path.join(_REAL_HOME, ".local/share/dresden-elektronik/deCONZ/zll.db")

PROFILE_HA      = 0x0104  # Home Automation profile
ENDPOINT        = 1
CLUSTER_ON_OFF  = 0x0006  # ZCL On/Off cluster
CLUSTER_TUYA    = 0xE001  # Tuya proprietary cluster — timer lives here
CMD_ON          = 0x01
CMD_OFF         = 0x00
CMD_TIMER       = 0xFE    # Tuya timer set command
TIMER_SUBCMD    = 0x0B    # Sub-command: write timer value


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------

def _open_db(db_path: str):
    import sqlite3
    path = os.path.expanduser(db_path)
    if not os.path.exists(path):
        print(f"deCONZ database not found: {path}")
        print("Use --db to specify the path, or --nwk to set the address manually.")
        sys.exit(1)
    return sqlite3.connect(path)


def list_devices(db_path: str):
    """Print all devices from the deCONZ database."""
    conn = _open_db(db_path)
    rows = conn.execute("SELECT mac, nwk FROM devices WHERE nwk != 0").fetchall()
    conn.close()
    if not rows:
        print("No devices found (coordinator is excluded).")
        return
    print(f"\n{'MAC address':<26} {'NWK (hex)':<12} NWK (decimal)")
    print("-" * 54)
    for mac, nwk in rows:
        print(f"{mac:<26} 0x{nwk:04X}       {nwk}")
    print()
    print("Note: deCONZ retains entries for devices that have left the network.")
    print("Tuya valve MACs start with a4:c1:38 — use that to identify them.")


def nwk_from_db(db_path: str) -> int | None:
    """
    Auto-detect device NWK address from the deCONZ database.
    Returns the NWK if exactly one non-coordinator device is found, else None.
    """
    conn = _open_db(db_path)
    rows = conn.execute("SELECT nwk FROM devices WHERE nwk != 0").fetchall()
    conn.close()
    if len(rows) == 1:
        return rows[0][0]
    return None


# ---------------------------------------------------------------------------
# ZCL frame construction
# ---------------------------------------------------------------------------

def zcl_frame(frame_ctrl: int, seq: int, cmd: int, payload: bytes = b"") -> bytes:
    return bytes([frame_ctrl, seq, cmd]) + payload


# ---------------------------------------------------------------------------
# Zigbee send
# ---------------------------------------------------------------------------

async def _send(port: str, device_nwk: int, cluster: int, zcl: bytes, label: str):
    from zigpy_deconz import api as deconz_api
    from zigpy_deconz import types as t

    class _NullApp:
        """Minimal app shim — we only send, never receive."""
        def packet_received(self, pkt): pass
        def handle_tx_confirm(self, *args, **kwargs): pass

    api = deconz_api.Deconz(
        app=_NullApp(),
        device_config={"path": port, "baudrate": 115200, "flow_control": None},
    )

    try:
        print(f"Connecting to ConBee on {port} ...")
        await api.connect()
        await asyncio.sleep(1.5)

        dst = t.DeconzAddressEndpoint()
        dst.address_mode = t.AddressMode.NWK
        dst.address = t.NWK(device_nwk)
        dst.endpoint = ENDPOINT

        print(f"Sending  {label}")
        print(f"  NWK    0x{device_nwk:04X}")
        print(f"  Cluster 0x{cluster:04X}")
        print(f"  ZCL    {zcl.hex(' ')}")

        await api.aps_data_request(
            req_id=1,
            dst_addr_ep=dst,
            profile=PROFILE_HA,
            cluster=cluster,
            src_ep=ENDPOINT,
            aps_payload=zcl,
            tx_options=t.DeconzTransmitOptions.USE_NWK_KEY_SECURITY,
            radius=30,
        )
        await asyncio.sleep(1)
        print("Sent successfully.")

    except PermissionError:
        print(f"\nPermission denied on {port}.")
        print("Fix with one of:")
        print("  sudo python3 valve_control.py ...")
        print("  sudo usermod -aG dialout $USER   (then log out and back in)")
        sys.exit(1)
    finally:
        await api.disconnect()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Configure the auto-off timer on a Moes ZWV-YC (TS0049) water valve.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  List paired devices to find the NWK address:
    python3 valve_control.py --list

  Set a 3-hour auto-off timer:
    python3 valve_control.py --nwk 0x31EA timer 10800

  Toggle on/off for testing:
    python3 valve_control.py --nwk 0x31EA on
    python3 valve_control.py --nwk 0x31EA off

Common timer values (seconds):
  30 min  =  1800     2 hours  =  7200
  1 hour  =  3600     3 hours  = 10800
        """,
    )
    parser.add_argument(
        "--port", default=DEFAULT_PORT,
        help=f"ConBee serial port (default: {DEFAULT_PORT})",
    )
    parser.add_argument(
        "--nwk", default=None,
        help="Device NWK address in hex (e.g. 0x31EA). Auto-detected if only one device is paired.",
    )
    parser.add_argument(
        "--db", default=DEFAULT_DB, metavar="PATH",
        help=f"Path to deCONZ zll.db, used to look up NWK (default: {DEFAULT_DB})",
    )
    parser.add_argument(
        "--list", action="store_true",
        help="List all paired devices in the deCONZ database and exit.",
    )
    parser.add_argument(
        "command", nargs="?", choices=["on", "off", "timer"],
        help="Command to send to the valve.",
    )
    parser.add_argument(
        "seconds", nargs="?", type=int,
        help="Auto-off duration in seconds (required for 'timer' command).",
    )
    args = parser.parse_args()

    if args.list:
        list_devices(args.db)
        return

    if not args.command:
        parser.print_help()
        sys.exit(0)

    # Resolve NWK address
    if args.nwk:
        device_nwk = int(args.nwk, 16) if args.nwk.startswith(("0x", "0X")) else int(args.nwk)
    else:
        device_nwk = nwk_from_db(args.db)
        if device_nwk is None:
            print("Could not auto-detect device NWK address (multiple devices in database).")
            print("Note: deCONZ keeps entries for devices that have left the network.")
            print("Run with --list to see all entries, identify your valve (MAC starts a4:c1:38),")
            print("then pass its address explicitly with --nwk 0xXXXX.")
            sys.exit(1)
        print(f"Auto-detected device NWK: 0x{device_nwk:04X}")

    # Build ZCL frame
    if args.command == "on":
        # ZCL cluster 0x0006 (On/Off), command 0x01 (On)
        # frame_ctrl 0x01 = cluster-specific, client-to-server
        zcl     = zcl_frame(0x01, 0x01, CMD_ON)
        cluster = CLUSTER_ON_OFF
        label   = "ON"

    elif args.command == "off":
        zcl     = zcl_frame(0x01, 0x01, CMD_OFF)
        cluster = CLUSTER_ON_OFF
        label   = "OFF"

    elif args.command == "timer":
        if args.seconds is None:
            print("The 'timer' command requires a duration in seconds.")
            print("  Example: timer 10800   (= 3 hours)")
            sys.exit(1)

        # ZCL frame sent to Tuya proprietary cluster 0xE001:
        #
        #   Byte 0 — frame control: 0x11
        #            bits 0-1: 01  = cluster-specific command
        #            bit    3: 0   = client-to-server
        #            bit    4: 1   = disable default response
        #
        #   Byte 1 — sequence number: 0x01 (arbitrary)
        #
        #   Byte 2 — command ID: 0xFE (Tuya timer command)
        #
        #   Byte 3 — sub-command: 0x0B (write timer value)
        #
        #   Bytes 4-7 — timer value as UInt32 big-endian (seconds)
        #
        # Example for 3 hours (10800 seconds = 0x00002A30):
        #   11 01 FE 0B 00 00 2A 30

        payload = bytes([TIMER_SUBCMD]) + args.seconds.to_bytes(4, "big")
        zcl     = zcl_frame(0x11, 0x01, CMD_TIMER, payload)
        cluster = CLUSTER_TUYA
        hours, remainder = divmod(args.seconds, 3600)
        minutes = remainder // 60
        label   = f"TIMER  {args.seconds}s  ({hours}h {minutes}m)"

    asyncio.run(_send(args.port, device_nwk, cluster, zcl, label))


if __name__ == "__main__":
    main()
