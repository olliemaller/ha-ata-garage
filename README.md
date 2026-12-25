<p align="center">
  <img src="https://raw.githubusercontent.com/olliemaller/ha-ata-garage/main/images/icon.png" alt="ATA Garage" width="96">
</p>

<p align="center">
  <a href="https://github.com/olliemaller/ha-ata-garage/releases"><img src="https://img.shields.io/github/v/release/olliemaller/ha-ata-garage?style=for-the-badge&color=FFFFFF&labelColor=000000" alt="Release"></a>
  <a href="https://github.com/olliemaller/ha-ata-garage/actions/workflows/validate.yml"><img src="https://img.shields.io/github/actions/workflow/status/olliemaller/ha-ata-garage/validate.yml?branch=main&style=for-the-badge&label=checks&labelColor=000000" alt="Checks"></a>
  <img src="https://img.shields.io/badge/Home%20Assistant-2025.8%2B-FFFFFF?style=for-the-badge&logo=homeassistant&logoColor=white&labelColor=000000" alt="Home Assistant 2025.8+">
  <a href="https://github.com/olliemaller/ha-ata-garage/blob/main/LICENSE"><img src="https://img.shields.io/github/license/olliemaller/ha-ata-garage?style=for-the-badge&label=licence&color=FFFFFF&labelColor=000000" alt="Licence"></a>
  <a href="https://maller.com.au/"><img src="https://img.shields.io/badge/Site-maller.com.au-FFFFFF?style=for-the-badge&labelColor=000000" alt="maller.com.au"></a>
</p>

<p align="center">
  <b>Your ATA garage door in Home Assistant.</b><br>
  Door, position, light, lockouts, presets, activity and alerts, through the Wi-Fi hub built into ATA Syncro openers. Local after pairing.
</p>

<p align="center">
  <a href="https://my.home-assistant.io/redirect/hacs_repository/?owner=olliemaller&repository=ha-ata-garage&category=integration"><img src="https://my.home-assistant.io/badges/marketplace_repository.svg" alt="Open in the Marketplace"></a>
  &nbsp;
  <a href="https://my.home-assistant.io/redirect/config_flow_start/?domain=ata_garage"><img src="https://my.home-assistant.io/badges/config_flow_start.svg" alt="Add integration"></a>
</p>

---

> [!IMPORTANT]
> **Unofficial.** Not affiliated with or endorsed by ATA (Automatic Technology
> Australia), B&D or SmartDoorDevices. Their names are used only to describe
> compatibility.

## Which openers?

ATA openers with the built-in Wi-Fi "Smart Hub" that the ATA app controls, such
as the Syncro V3. The hub is made by SmartDoorDevices. Other brands use it
too, but pairing needs a code from the ATA app, so they don't work.

## What you get

For each door:

| Entity | What |
|---|---|
| Cover | Open, close, stop, and position in 5 % steps where the opener supports it. Shows opening and closing while it moves. |
| Light | The opener's light |
| Switches | Auxiliary output, remote lockout, phone lockout |
| Buttons | Your partial-open presets, named as in the app (Pet, Parcel...) |
| Door state | Open, closed, opening, closing, partly open |
| Last activity | The hub's own words, such as "Closed by Remote control" |
| Last opened, Last closed | When, from the hub's activity log |
| Last used by | What moved the door last, such as "Remote control" or a phone's name |
| Opened today | Times the door has opened since midnight |
| Open for | Minutes since the door left the closed position, 0 while closed |
| Hub alert | The latest notice or alert in the hub's log |
| Activity event | Fires as `opening`, `opened`, `closing`, `closed`, `stopped`, `alert`, or `activity` for anything else |
| Problem | On while the hub reports a warning for the door. The hub's words are in the `messages` attribute. |
| Open too long | On once the door has been open longer than you choose (15 minutes by default, 0 turns it off) |

For the hub: its Wi-Fi signal, firmware and serial number.

The **Set timing** action (`ata_garage.set_timing`) writes the opener's light
time, auto-close time, beam auto-close time and auxiliary output time. The hub
has no way to read them back, so Home Assistant can't show the current values. Only
administrators can run it, because auto-close moves the door unattended.
Automations can use it too, unless a user who isn't an administrator runs them by hand.

Opening, moving to a position or preset, and the auxiliary output fail with an error
if the hub isn't ready within 10 seconds: the command is then not sent. Close and stop
have no such limit.

If the hub doesn't confirm a command and the door's status doesn't show what you asked
for, you get an error saying the door may have moved: check it before trying again. There
are limits. Any movement of the door confirms a preset, and any movement towards it a
set position, even one that began just before. An "on" status from just before confirms
turning on the auxiliary output. **Set timing** needs the hub's own confirmation. For up
to a few minutes after another command, Set timing may stay unconfirmed and a refusal may
show as not confirmed, even on a command that worked if it was the other one that was
refused.

Wall buttons and remotes show within about two seconds: the integration reads the
hub's change queue every two seconds and every door every 30 seconds.

## Installation

### Marketplace (Home Assistant 2026.11 and later)

1. Select **Open in the Marketplace** above. Or go to **Settings → Marketplace**, select
   **Add from link** and enter `olliemaller/ha-ata-garage`. Adding from a link needs
   GitHub connected; the Marketplace asks for it.
2. Open **ATA Garage**, select **Install** and restart Home Assistant.

### HACS (older versions)

1. Open HACS, choose **Custom repositories**, and add
   `https://github.com/olliemaller/ha-ata-garage` as an **Integration**.
2. Install **ATA Garage** and restart Home Assistant.

### Manual

Copy `custom_components/ata_garage` into your `config/custom_components` folder
and restart Home Assistant.

## Set up

1. In the ATA app, open **Settings → Users → Add user**. Note the activation code
   and password. Give Home Assistant a user of its own: the hub keeps one session
   per user, so sharing a user with another integration logs both out.
2. In Home Assistant, go to **Settings → Devices & services → Add integration →
   ATA Garage**. The hub's address is filled in if it answers on your network.
3. Enter the code and password.

Pairing contacts ATA's server once, to redeem the code. After that
everything stays on your network.

Give the hub a fixed IP address in your router. If its address changes anyway, the
integration looks for it and follows it, as long as it shows the same certificate.

Home Assistant remembers the hub's certificate and sends its pairing to nothing else.
If the certificate changes, for example after a reset or replacement, you are asked
under **Settings → Devices & services** before the new one is trusted.

## Automations

Notify when a door is left open:

```yaml
triggers:
  - trigger: state
    entity_id: binary_sensor.garage_open_too_long
    to: "on"
actions:
  - action: notify.notify
    data:
      message: The garage door has been open for a while.
```

Act on the hub's alerts:

```yaml
triggers:
  - trigger: state
    entity_id: event.garage_activity
    attribute: event_type
    to: alert
actions:
  - action: notify.notify
    data:
      message: "Garage: {{ trigger.to_state.attributes.text }}"
```

## Fixed compared with other integrations

- Hubs with more than one door report each door's own status (others report the
  first door for every door).
- One session shared by every request, renewed before it expires, so no
  403 loops.

## Credits

Built on [aioatagarage](https://github.com/olliemaller/aioatagarage), which owes the
protocol to [haids3/bnd-garage-client](https://github.com/haids3/bnd-garage-client),
THE-MAVER1CK's research and [dgaust/bnd-garage](https://github.com/dgaust/bnd-garage).

## Licence

MIT. See [LICENSE](LICENSE).
