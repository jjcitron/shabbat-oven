#!/usr/bin/env python3
"""Custom Shabbat oven control for GE SmartHQ (Light ON + Bake 200F, untimed)."""
import argparse
import asyncio
import logging
import os
import sys
import traceback

import aiohttp
from gehomesdk import (
    EVENT_APPLIANCE_INITIAL_UPDATE,
    ErdApplianceType,
    ErdCode,
    GeWebsocketClient,
)
from gehomesdk.erd.values.oven import (
    ErdOvenLightLevel,
    ErdOvenState,
    OvenCookMode,
    OvenCookSetting,
)


def load_env_file(path=os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")):
    """Load KEY=VALUE lines from a private, gitignored .env next to this script (env vars win)."""
    if not os.path.isfile(path):
        return
    with open(path) as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


load_env_file()

OVEN_TYPES = {
    ErdApplianceType.OVEN,
    ErdApplianceType.ELECTRIC_RANGE,
    ErdApplianceType.GAS_RANGE,
    ErdApplianceType.PIZZA_OVEN,
    ErdApplianceType.TOASTER_OVEN,
}


async def run(mode: str, temp: int, timeout: int, debug: bool) -> int:
    if debug:
        logging.basicConfig(level=logging.DEBUG)
    email = os.environ.get("SMARTHQ_EMAIL", "joeljcitron@gmail.com")
    password = os.environ.get("SMARTHQ_PASSWORD", "")
    if not password:
        print("ERROR: SMARTHQ_PASSWORD is not set.", file=sys.stderr)
        return 2

    loop = asyncio.get_running_loop()
    client = GeWebsocketClient(email, password, region="US", event_loop=loop)
    done = asyncio.Event()
    result = {"code": 5}

    async def on_init(appl):
        if appl.appliance_type not in OVEN_TYPES:
            return
        remote = appl.get_erd_value(ErdCode.UPPER_OVEN_REMOTE_ENABLED)
        cur_mode = appl.get_erd_value(ErdCode.UPPER_OVEN_COOK_MODE)
        cur_state = appl.get_erd_value(ErdCode.UPPER_OVEN_CURRENT_STATE)
        cur_light = appl.get_erd_value(ErdCode.UPPER_OVEN_LIGHT)
        shutoff_12h = appl.get_erd_value(ErdCode.HOUR_12_SHUTOFF_ENABLED)
        print(
            f"BEFORE: mac={appl.mac_addr} remote={remote} mode={cur_mode} "
            f"state={cur_state} light={cur_light} 12h_shutoff={shutoff_12h}"
        )
        if mode == "status":
            result["code"] = 0
            done.set()
            return

        if mode == "on":
            if not remote:
                print("ERROR: UPPER_OVEN_REMOTE_ENABLED is False; enable Remote Enable on the oven panel.", file=sys.stderr)
                result["code"] = 8
                done.set()
                return
            await appl.async_set_erd_value(ErdCode.UPPER_OVEN_LIGHT, ErdOvenLightLevel.HIGH)
            setting = OvenCookSetting(
                cook_mode=OvenCookMode(ErdOvenState.BAKE, False, False, False),
                temperature=temp,
            )
            await appl.async_set_erd_value(ErdCode.UPPER_OVEN_COOK_MODE, setting)
        elif mode == "off":
            setting = OvenCookSetting(
                cook_mode=OvenCookMode(ErdOvenState.NO_MODE, False, False, False),
                temperature=0,
            )
            await appl.async_set_erd_value(ErdCode.UPPER_OVEN_COOK_MODE, setting)
            await appl.async_set_erd_value(ErdCode.UPPER_OVEN_LIGHT, ErdOvenLightLevel.OFF)

        await asyncio.sleep(4)
        await appl.async_request_update()
        await asyncio.sleep(2)

        after_mode = appl.get_erd_value(ErdCode.UPPER_OVEN_COOK_MODE)
        after_state = appl.get_erd_value(ErdCode.UPPER_OVEN_CURRENT_STATE)
        after_temp = appl.get_erd_value(ErdCode.UPPER_OVEN_DISPLAY_TEMPERATURE)
        after_light = appl.get_erd_value(ErdCode.UPPER_OVEN_LIGHT)
        print(
            f"VERIFIED: mac={appl.mac_addr} mode={after_mode} state={after_state} "
            f"disp_temp={after_temp} light={after_light}"
        )
        if mode == "on":
            ok = (after_mode.temperature == temp) and (after_light == ErdOvenLightLevel.HIGH)
            result["code"] = 0 if ok else 6
        else:
            ok = (after_mode.temperature == 0) and (after_light == ErdOvenLightLevel.OFF)
            result["code"] = 0 if ok else 6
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
            if task.done() and not task.cancelled() and task.exception():
                traceback.print_exception(task.exception())
            try:
                await client.disconnect()
            except Exception:
                pass
            task.cancel()
    return result["code"]


def main() -> int:
    p = argparse.ArgumentParser(description="Control GE SmartHQ custom Shabbat oven mode")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--on", action="store_const", const="on", dest="mode")
    g.add_argument("--off", action="store_const", const="off", dest="mode")
    g.add_argument("--status", action="store_const", const="status", dest="mode")
    p.set_defaults(mode="on")
    p.add_argument("--temp", type=int, default=200)
    p.add_argument("--timeout", type=int, default=25)
    p.add_argument("--debug", action="store_true")
    args = p.parse_args()
    return asyncio.run(run(args.mode, args.temp, args.timeout, args.debug))


if __name__ == "__main__":
    sys.exit(main())
