# Changelog

## 0.3.0

Released 25 December 2026.

- New sensors for each door: Last opened, Last closed, Last used by, Opened today,
  Open for and Hub alert.
- **Changed:** the Activity event now fires as `opening`, `opened`, `closing`,
  `closed` or `stopped`. `activity` is left for everything else, so update
  automations that wait for it. `alert` works as before.
- The Activity event also fires when the door finishes moving. The hub rewrites its
  latest entry then, which was missed.
- "Open too long" keeps counting over a restart instead of starting again.
- Fixed the `via_device` deprecation warnings Home Assistant logged at every start.
- Open, stop and close have now been tried on a real hub and door.

## 0.2.0

Released 25 December 2026. Pairing and reading the door have been tried on a real hub.
The door commands have only been tested against a simulated one so far, so watch the
door the first time you use them.

- Pairing works with codes from the ATA app. They were sent to another brand's
  server, which refused them. The code and password now go to ATA's own
  server, and its certificate is checked.
- Openers of other brands with the same hub, such as B&D, can no longer be paired.
  Existing pairings carry on.
- A refused code or an unreachable server is written to the log.
- The hub's certificate is pinned, and the pairing is only sent to a hub that shows
  it. Existing setups learn it the next time they connect to their configured
  address. If the certificate changes, Home Assistant asks before trusting it.
- The hub is followed to a new address only if the certificate there matches. It is
  now also looked for while the integration is starting, and again after every
  three failed reads instead of once.
- A command the hub doesn't confirm now fails with an error saying so, unless the
  door's status shows what was asked for, instead of looking as if it had worked. It
  is never sent again on its own.
- An open, position, preset or auxiliary output command that can't be sent within
  10 seconds fails instead of running late. Close and stop have no such limit, and
  Stop no longer waits for an earlier command to finish.
- **Set timing** needs an administrator when a user runs it. Automations can still
  use it.
- A refused pairing is noticed at once, not only at the next full read. Temporary
  refusals no longer ask you to pair again.
- A failed or malformed read no longer removes the doors, and an older status or
  activity no longer replaces a newer one or fires twice.
- Diagnostics leave out hub, door and preset names and the activity text.
- The question whether to trust a changed certificate goes away once the hub answers
  with its own certificate again or is found at a new address, and makes way for
  pairing again if the hub refuses the pairing. While the integration is running,
  the hub is asked once more before another certificate is trusted.
- An activity with an impossible time shows without one, instead of keeping the
  sensors from updating.

## 0.1.1

Released 21 December 2026.

- Integration icon, shown in Home Assistant and HACS.
- Type check fix for Home Assistant 2026.10 and later. No change in behaviour.

## 0.1.0

Released 21 December 2026. First release.

- Pair with an activation code from the ATA app; the hub's address is found on
  the network and followed if it changes.
- Cover with position, light, auxiliary output, remote and phone lockouts,
  preset buttons, door state, last activity and hub Wi-Fi signal.
- Activity event entity, Problem sensor for the hub's warnings, and Open too
  long sensor with a configurable limit.
- Set timing action for light, auto-close, beam auto-close and auxiliary times.
- Changes from wall buttons and remotes show within about two seconds.
- Reauthentication, reconfiguration and diagnostics.
