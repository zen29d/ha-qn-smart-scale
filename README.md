# QN Smart Scale (Bluetooth) for Home Assistant

Read your **weight straight from a QN ("QN-Scale") Bluetooth body scale**: locally, with no cloud, no phone app and
no account. QN (Qingniu/Yolanda) is the chipset inside many budget smart scales; this integration was built and
tested with the **HealthifyMe Smart Scale**, which advertises as `QN-Scale`.

## What you get

One device per scale, with:

| Entity | What |
| --- | --- |
| Weight | kg, 0.01 kg resolution, the stable reading of each weigh-in |
| Impedance | Ω, the body impedance the scale measures through your feet (median of the final readings) |
| Last weigh-in | when the last weight was taken |
| Battery | % (diagnostic), read at each weigh-in |

Values are kept across restarts: the scale sleeps between weigh-ins, so the entities never go *unavailable*.
Body-fat style figures are not calculated: they would only be estimates from impedance, height and age.

## How it works

The scale only advertises while you stand on it, and its broadcasts don't carry the weight. When Home Assistant sees
it wake, this integration connects, configures it (kg), sends the time and reads the measurement packets until the
reading is final. It uses Home Assistant's own Bluetooth stack, so the built-in adapter and
[ESPHome Bluetooth proxies](https://esphome.io/components/bluetooth_proxy.html) both work.

**One device at a time:** the scale talks to whichever device connects first. If the phone app is open nearby it
may win, and that weigh-in won't reach Home Assistant.

## Install

### HACS

1. HACS → ⋮ → **Custom repositories** → add `https://github.com/zen29d/ha-qn-scale`, category **Integration**.
2. Install **QN Smart Scale (Bluetooth)**, then restart Home Assistant.

### Manual

Copy `custom_components/qn_scale` into your `config/custom_components/` folder and restart Home Assistant.

## Set up

Step on the scale. Home Assistant shows **QN Smart Scale discovered** under Settings → Devices & services: confirm it.
(Or Add integration → QN Smart Scale while the scale is on.)

Requirements: Home Assistant with a working Bluetooth adapter, or an ESPHome Bluetooth proxy within range of the
scale (with `active: true`).

## Protocol

Documented in [`protocol.py`](custom_components/qn_scale/protocol.py) (FFF0 service: FFF1 notify, FFF2 write;
weight in 0.01 kg, big-endian; final-state flag; checksum on every packet). The tests replay a real weigh-in:

```sh
python3 -m pytest tests/
```

Other QN models may use the older FFE0 service or report weight in 0.1 kg: they are not supported yet. Open an
issue with a debug log (`custom_components.qn_scale: debug`) if yours doesn't work.

## Troubleshooting

- **Not discovered:** step on the scale and stay on; check Settings → Bluetooth sees `QN-Scale`; move the scale
  closer or add an ESPHome Bluetooth proxy.
- **Weigh-in missing:** close the phone app or turn off the phone's Bluetooth.
- **Diagnostics:** Settings → Devices & services → QN Smart Scale → ⋮ → Download diagnostics.

## License

GPL-3.0
