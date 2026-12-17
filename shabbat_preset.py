#!/usr/bin/env python3
"""Preset GE SmartHQ upper oven: delayed Bake (default 200F, light HIGH) starting at an
absolute clock time, timed cook (default 25h) with auto shut-off.

Builds the UPPER_OVEN_COOK_MODE (0x5100) hex payload by hand because the SDK's
erd_encode_timespan uses timedelta.seconds and drops days (25h would encode wrongly).
Dry-run by default (prints payload only); pass --apply to send.
"""
import argparse
import asyncio
import os
import sys

from shabbat_oven import OVEN_TYPES  # also loads the private .env

MODE_BAKE_DELAYSTART = 3             # untimed delayed bake
MODE_BAKETIMEDSHUTOFF_DELAYSTART = 7  # timed delayed bake, auto shut-off


def u16(n: int) -> str:
    if not 0 <= n <= 0xFFFF:
        raise ValueError(f"value {n} out of 16-bit range")
    return f"{n:04X}"


def build_payload(mode: int, temp: int, cook_min: int, start_min: int) -> str:
    # mode(1) temp(2) cook_time(2) probe_temp(2) delay(2, absolute HH*60+MM) twotemp_temp(2) twotemp_time(2)
    return f"{mode:02X}" + u16(temp) + u16(cook_min) + u16(0) + u16(start_min) + u16(0) + u16(0)


def parse_hhmm(s: str) -> int:
    hh, mm = s.split(":")
    hh, mm = int(hh), int(mm)
    if not (0 <= hh < 24 and 0 <= mm < 60):
        raise argparse.ArgumentTypeError(f"bad time {s!r}")
    return hh * 60 + mm


async def apply(payload: str, mode: int, temp: int, cook_min: int, timeout: int) -> int:
    import aiohttp
    from gehomesdk import EVENT_APPLIANCE_INITIAL_UPDATE, ErdCode, GeWebsocketClient
    from gehomesdk.erd.values.oven import ErdOvenLightLevel

    email = os.environ.get("SMARTHQ_EMAIL", "joeljcitron@gmail.com")
    password = os.environ.get("SMARTHQ_PASSWORD", "")
    if not password:
        print("ERROR: SMARTHQ_PASSWORD is not set.", file=sys.stderr)
        return 2

    client = GeWebsocketClient(email, password, region="US", event_loop=asyncio.get_running_loop())
    done = asyncio.Event()
    result = {"code": 5}

    async def on_init(appl):
        if appl.appliance_type not in OVEN_TYPES:
            return
        try:
            if not appl.get_erd_value(ErdCode.UPPER_OVEN_REMOTE_ENABLED):
                print("ERROR: UPPER_OVEN_REMOTE_ENABLED is False; enable Remote on the oven panel.", file=sys.stderr)
                result["code"] = 8
                return
            await appl.async_set_erd_value(ErdCode.UPPER_OVEN_LIGHT, ErdOvenLightLevel.HIGH)
            # Raw hex write, bypassing the SDK encoder.
            await appl.client.async_set_erd_value(appl, ErdCode.UPPER_OVEN_COOK_MODE, payload)
            await asyncio.sleep(5)
            await appl.async_request_update()
            await asyncio.sleep(2)

            setting = appl.get_erd_value(ErdCode.UPPER_OVEN_COOK_MODE)
            raw = getattr(setting, "raw_string", None) or ""
            light = appl.get_erd_value(ErdCode.UPPER_OVEN_LIGHT)
            print(f"SENT:     {payload}")
            print(f"READBACK: raw={raw}")
            print(f"  mode={getattr(setting, 'cook_mode', None)} temp={getattr(setting, 'temperature', None)} "
                  f"cook_time={getattr(setting, 'cook_time', None)} delay_time={getattr(setting, 'delay_time', None)}")
            print(f"  light={light} current_state={appl.get_erd_value(ErdCode.UPPER_OVEN_CURRENT_STATE)} "
                  f"delay_remaining={appl.get_erd_value(ErdCode.UPPER_OVEN_DELAY_TIME_REMAINING)}")

            if len(raw) < 10:
                print("FAIL: no usable cook-mode readback.", file=sys.stderr)
                result["code"] = 6
                return
            rb_mode, rb_temp, rb_cook = int(raw[0:2], 16), int(raw[2:6], 16), int(raw[6:10], 16)
            errors = []
            if rb_mode != mode:
                if mode == MODE_BAKETIMEDSHUTOFF_DELAYSTART:
                    errors.append(f"oven did NOT accept timed delayed bake (mode {mode}); readback mode={rb_mode}. "
                                  "Consider --untimed (no auto fallback was done).")
                else:
                    errors.append(f"expected mode {mode}, readback mode={rb_mode}")
            if mode == MODE_BAKETIMEDSHUTOFF_DELAYSTART and rb_cook != cook_min:
                errors.append(f"cook time not accepted: sent {cook_min} min, readback {rb_cook} min")
            if rb_temp != temp:
                errors.append(f"temp mismatch: sent {temp}, readback {rb_temp}")
            if light != ErdOvenLightLevel.HIGH:
                errors.append(f"light is {light}, expected HIGH")
            for e in errors:
                print(f"FAIL: {e}", file=sys.stderr)
            if not errors:
                print("OK: delayed bake preset confirmed.")
            result["code"] = 6 if errors else 0
        finally:
            done.set()

    client.add_event_handler(EVENT_APPLIANCE_INITIAL_UPDATE, on_init)
    async with aiohttp.ClientSession() as session:
        task = asyncio.create_task(client.async_get_credentials_and_run(session))
        try:
            await asyncio.wait_for(done.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            print("ERROR: Timed out waiting for SmartHQ oven.", file=sys.stderr)
            result["code"] = 4
        finally:
            try:
                await client.disconnect()
            except Exception:
                pass
            task.cancel()
    return result["code"]


def main() -> int:
    p = argparse.ArgumentParser(description="Preset delayed timed Bake on GE SmartHQ upper oven")
    p.add_argument("--apply", action="store_true", help="send to oven (default: dry-run)")
    p.add_argument("--start", type=parse_hhmm, default=parse_hhmm("16:10"), help="absolute start HH:MM (local)")
    p.add_argument("--temp", type=int, default=200)
    p.add_argument("--cook-hours", type=float, default=25)
    p.add_argument("--untimed", action="store_true", help="mode 3 (delayed bake, no cook time / no auto-off)")
    p.add_argument("--timeout", type=int, default=30)
    a = p.parse_args()

    mode = MODE_BAKE_DELAYSTART if a.untimed else MODE_BAKETIMEDSHUTOFF_DELAYSTART
    cook_min = 0 if a.untimed else round(a.cook_hours * 60)
    payload = build_payload(mode, a.temp, cook_min, a.start)
    print(f"mode={mode} temp={a.temp}F cook_time={cook_min}min "
          f"start={a.start // 60:02d}:{a.start % 60:02d} (delay field={a.start})")
    print(f"payload 0x5100 = {payload}")
    if not a.apply:
        print("DRY RUN: nothing sent (use --apply).")
        return 0
    return asyncio.run(apply(payload, mode, a.temp, cook_min, a.timeout))


if __name__ == "__main__":
    sys.exit(main())
