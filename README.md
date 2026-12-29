# Samsung Media Local

A Home Assistant integration for Samsung soundbars using local IP Control
over HTTPS on port 1516. No SmartThings cloud token or subscription is required.

**Draft.** Offline tests pass; real Home Assistant loading and hardware behavior
have not been validated. TV support is outside the current scope.

## Controls

- One media player: volume slider, volume steps, absolute mute, direct input
  selection, power state and power off. Power-on is not supported.
- `samsung_media_local.next_input`, targeting the media player.
- Status polling every five seconds and readback after commands. A failed poll
  makes the entity unavailable; an acknowledgement alone does not update state.

The input profile is TV ARC, HDMI1, Wi-Fi, Bluetooth, D.IN, in that order.
Input availability depends on the device and needs hardware verification.
ARC and eARC both display as TV ARC. An unrecognized input stays unknown,
and Next input refuses to guess.

The slider maps directly to the soundbar's 0–100 scale. If absolute volume
is unsupported or ignored, the client tries volume keys and reads after each
step. This fallback refuses gaps over 25 steps and stops if volume does not
move. Each operation has a 25-second deadline.

Device changes can take time. An action reported as unconfirmed may still have
changed hardware; the next poll reconciles the displayed state.
Input changes allow five confirmation reads, spaced half a second apart,
without repeating the input command.

## Requirements

The HA adapter targets Core 2026.12.2's APIs. It uses HA's existing `aiohttp`
and `probatio` libraries, whose versions are managed by HA. There are no added
runtime or development dependencies and nothing to install for offline tests.

Any future dependency must use an exact version released at least 14 days
before installation, including all transitive dependencies.

## Offline checks

```sh
python3.14 -m unittest discover -s tests -v
python3.14 -m compileall -q custom_components tests
```

Tests use synthetic responses and a fake HTTP session, with no network or
credential access. Adapter tests use HA interface doubles, not a real HA runtime.

## HACS installation

1. In HACS, open **⋮ → Custom repositories**.
2. Add `https://github.com/capJavert/ha-samsung-media`, type **Integration**.
3. Find **Samsung Media Local**, download it, and restart Home Assistant.
4. Open **Settings → Devices & services → Add integration → Samsung Media Local**.
5. Enter the soundbar's reserved LAN IP address. IP Control must already be enabled.

HACS downloads the default branch; no release or additional packages are needed.
Back up your HA configuration before installation.

## Manual installation

1. Back up your HA configuration before changes.
2. Copy `custom_components/samsung_media_local/` into HA's
   `/config/custom_components/samsung_media_local/`.
3. Restart HA and add **Samsung Media Local** in Settings > Devices & services.
4. Enter the soundbar's reserved LAN IP address, without a scheme, port or path.
   IP Control must already be enabled. Only literal private IPs are accepted.
5. Compare the readings with the physical device before testing controls.

Setup authenticates locally and reads status without sending control commands.
Creating a local access token can affect another IP Control client's token.
Only the host is stored in the config entry; the token stays in memory.

Entries are identified by their reserved IP address. Keep the reservation
stable: address reconfiguration is not implemented yet.

## Security and integration boundaries

Samsung's self-signed certificate is accepted on the device connection, without
certificate pinning. An attacker impersonating the soundbar on the LAN remains
a risk. HTTP redirects are refused, replies are size-limited, and errors exclude
raw replies, credentials and URLs.

The client renews authentication once for certain explicit API errors.
Transport failures are not retried, to avoid repeating relative key steps
after an uncertain timeout.

The integration adds no HTTP endpoints or arbitrary-RPC actions. It logs no
tokens or raw replies and does not expose them as entity attributes. It does
not modify SmartThings registration, automations, dashboards or other integrations.
HA assigns new entity IDs; existing cloud entities are not taken over.

## API references

- [IP Control soundbar client](https://github.com/IDmedia/hass-samsung_soundbar)
- [JSON-RPC behavior notes](https://github.com/c-kick/ha-smartthings-soundbar-extras/blob/main/docs/features.md)
