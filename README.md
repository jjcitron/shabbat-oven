# shabbat-oven

Custom Shabbat oven control for GE SmartHQ (`GGF600AV1SS` and compatible GE ovens).

Turns the oven light **ON** (`HIGH`) and starts **Bake 200°F** untimed (relying on 12-hour auto-shutoff being disabled on the oven so it stays on past 12 hours), and turns both off afterward.

## Setup

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Usage

Requires `SMARTHQ_PASSWORD` in the environment (`SMARTHQ_EMAIL` defaults to `joeljcitron@gmail.com`). Never commit credentials.

> **Note:** **Remote Enable** must be turned on at the oven front panel for SmartHQ to accept `Bake` commands.

```bash
# Turn on custom Shabbat mode (Light HIGH + Bake 200F)
.venv/bin/python shabbat_oven.py --on

# Check current status
.venv/bin/python shabbat_oven.py --status

# Turn oven and light off (e.g. after 25 hours / after Shabbat)
.venv/bin/python shabbat_oven.py --off
```
