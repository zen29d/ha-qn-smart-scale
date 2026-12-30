# QN Smart Scale for Home Assistant

Read your **weight straight from a QN ("QN-Scale") Bluetooth body scale**: locally, with no cloud, no phone app and
no account. QN (Qingniu/Yolanda) is the chipset inside many budget smart scales; this integration was built and
tested with the **HealthifyMe Smart Scale**, which advertises as `QN-Scale`.

The Binary Panda article [My Weight, Without the Subscription Crap](https://binarypanda.me/posts/healthifyme-scale-home-assistant/) follows the Bluetooth protocol investigation, local Home Assistant integration, and multi-person measurement workflow.

## What you get

One device per scale, with:

| Entity | What |
| --- | --- |
| Weight | kg, 0.01 kg resolution, the stable reading of each weigh-in |
| Impedance | Ω, the body impedance measured through bare feet: the average of the two values the scale sends (only the first if they differ by more than 20 %); the raw values are in diagnostics and the event. *Unknown* when there was no skin contact (socks) |
| Last weigh-in | when the last weight was taken |
| Battery | % (diagnostic), read at each weigh-in |
| Last session | diagnostic: what happened when the scale last woke (connecting, connect failed with RSSI, weighed X kg) |
| Assigned to | who the last weigh-in belongs to (only with profiles, see below) |

Values are kept across restarts: the scale sleeps between weigh-ins, so the entities never go *unavailable*.
Body-fat style figures are not calculated: they would only be estimates from impedance, height and age.

The device page shows the scale's firmware and manufacturer once it has been read.

## People (profiles)

Several people on one scale: add each person under **Settings → Devices & services → QN Smart Scale → Configure →
Add a person**. Each person gets their own device with Weight, Impedance and Last weigh-in.

Every weigh-in lands on the scale first, then goes to a person:

- **By hand** (default): pick the person in the scale's *Assigned to* selector, or tap their button in a phone
  notification (see below). Picking someone else later moves the reading, and the first person gets their earlier
  value back, so a wrong tap is harmless.
- **Automatically** (Configure → Auto-assignment, off by default): a weigh-in goes to the one person whose last
  weight is within the tolerance (2 kg by default). If two people are that close, or nobody is, it waits for you.
  The scale can't tell people apart beyond weight, so similar weights always ask.

### Body figures (estimates)

Give a person their height and sex, optionally birth year (Configure → Edit a person; each field explains itself),
and they also get:

| Sensor | Needs | How |
| --- | --- | --- |
| BMI | height | weight / height² |
| BMR (estimate) | height, birth year, sex; adults | Mifflin-St Jeor (1990), kcal/day at rest |
| Fat-free mass (estimate) | height, sex, impedance; ages 12-94 if birth year is set | Sun et al. 2003 (NHANES III) |
| Body fat (estimate) | same | (weight − fat-free mass) / weight |

The scale measures only weight and impedance: these come from population formulas, like the figures in the scale
makers' apps. The body-fat equation was built with hand-to-foot impedance; a foot-to-foot scale reads mostly the
legs, so use body fat as a trend for one person, not an absolute number. A weigh-in without impedance (socks) gives
no body fat; results outside 2-70 % are not shown.
Without a birth year the person is assumed to be an adult (the sensor's `note` attribute says so).

People are separate devices (not under the scale), so they also work as their own dashboard cards.

Each weigh-in fires the event `qn_scale_weigh_in` with `weight_kg`, `impedance_ohm` (and the raw `impedance1_ohm`, `impedance2_ohm`),
`assigned_to`, `candidates` (people within the tolerance) and `actions`: ready-made notification buttons, likely
people first, at most three. A tapped button (`QN_SCALE_ASSIGN_<id>`) is handled by the integration itself, so the
notification only needs to show them:

```yaml
automation:
  - alias: "Scale: who weighed in?"
    triggers:
      - trigger: event
        event_type: qn_scale_weigh_in
    actions:
      - action: notify.mobile_app_my_phone
        data:
          title: "Weigh-in"
          message: "{{ trigger.event.data.weight_kg }} kg: who was it?"
          data:
            tag: qn-scale-weigh-in
            actions: "{{ trigger.event.data.actions }}"
```

## How it works

![QN Smart Scale local Bluetooth protocol and data flow: the scale advertises locally, Home Assistant opens the GATT session, and the integration publishes measured values before optional person assignment and local estimates.](https://binarypanda.me/assets/images/qn_scale/data-flow.png)

The scale only advertises while you stand on it, and its broadcasts don't carry the weight. When Home Assistant sees
it wake, this integration connects, configures it (kg), sends the time and reads the measurement packets until the
reading is final. Home Assistant only reports an advert when it changes and a
repeat weigh-in sends the same one, so the integration also watches the scale's last-seen time. It uses Home Assistant's own Bluetooth stack, so the built-in adapter and
[ESPHome Bluetooth proxies](https://esphome.io/components/bluetooth_proxy.html) both work.

**One device at a time:** the scale talks to whichever device connects first. If the phone app is open nearby it
may win, and that weigh-in won't reach Home Assistant.

## Install

### HACS

1. HACS → ⋮ → **Custom repositories** → add `https://github.com/zen29d/ha-qn-smart-scale`, category **Integration**.
2. Install **QN Smart Scale**, then restart Home Assistant.

### Manual

Copy `custom_components/qn_scale` into your `config/custom_components/` folder and restart Home Assistant.

## Set up

Step on the scale. Home Assistant shows **QN Smart Scale discovered** under Settings → Devices & services: confirm it.
(Or Add integration → QN Smart Scale while the scale is on.)

Requirements: Home Assistant with a working Bluetooth adapter, or an ESPHome Bluetooth proxy within range of the
scale (with `active: true`).

**Units:** Home Assistant always records kg. To see pounds in Home Assistant, set *Unit of measurement* to lb in a
Weight sensor's settings. The scale's own display unit is under Configure → Settings → *Scale display unit*.

## Protocol

Documented in [`protocol.py`](custom_components/qn_scale/protocol.py) (FFF0 service: FFF1 notify, FFF2 write;
weight in 0.01 kg, big-endian; final-state flag; checksum on every packet). The tests replay a real weigh-in:

```sh
python3 -m pytest tests/
```

Other QN models may use the older FFE0 service or report weight in 0.1 kg: they are not supported yet. Open an
issue with a debug log (`custom_components.qn_scale: debug`) if yours doesn't work.

## Other scales

Found automatically: scales advertising as `QN-Scale`. Read: those using the FFF0 layout with weight in 0.01 kg (as
the HealthifyMe Smart Scale does). Other QN variants and other brands aren't supported yet, but the integration
still records what they send, so support can be added:

1. Add debug logging (or use Settings → Devices & services → QN Smart Scale → ⋮ → Enable debug logging):
   ```yaml
   logger:
     logs:
       custom_components.qn_scale: debug
   ```
2. Step on the scale. The log shows the advert, the scale's GATT layout and every packet (`rx <seconds> <char> <hex>`).
   A scale without the FFF0 layout gets *Last session: unknown scale layout*, and everything it notifies is recorded
   without writing anything to it.
3. Download diagnostics: the same data from the last session (up to 600 packets), with the MAC address blanked out.
   Attach it to an issue with the weight the scale's display showed.

## Troubleshooting

- **Not discovered:** step on the scale and stay on; check Settings → Bluetooth sees `QN-Scale`; move the scale
  closer or add an ESPHome Bluetooth proxy.
- **Weigh-in missing:** look at *Last session*. `connect failed (RSSI −80)` means the signal is too weak: move
  the scale closer or add a proxy. Otherwise close the phone app or turn off the phone's Bluetooth.
- **Diagnostics:** Settings → Devices & services → QN Smart Scale → ⋮ → Download diagnostics.

## License

GPL-3.0
