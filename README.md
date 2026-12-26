# Carlo Gavazzi EM24-E1 for Home Assistant

Local, read-only Home Assistant custom integration for Carlo Gavazzi EM24-E1
Ethernet energy meters (AV2/AV5 X, PFA/PFB; identification codes 1648–1653).

## Features

- 54 entities: 52 register-based measurements and 2 calculated net power values.
- All entities for each physical meter grouped under one device.
- Configuration and reconfiguration via the Home Assistant UI (English/Dutch).
- Multiple meters identified by serial number, with independent polling intervals.
- Energy dashboard compatible cumulative import/export sensors.
- Automatic communication recovery. No YAML, cloud, or external dependencies.
- No write commands are implemented.

## HACS installation

In HACS, open the three-dot menu, choose **Custom repositories**, add the URL
of this repository and select **Integration**. Search for **Carlo Gavazzi EM24-E1**,
download, and restart Home Assistant. This is a custom repository, not a default
HACS catalog listing.

In **Settings → Devices & services → Add integration**, select **Carlo Gavazzi EM24-E1**.
Enter the meter's IP address or hostname, port (default 502), unit ID (default 1),
and polling interval (default 5 seconds; configurable from 1 to 300 seconds).
Repeat for each physical EM24-E1. Use **Reconfigure** on the existing integration
entry to change connection settings for the same meter.

### Manual installation

Copy `custom_components/carlo_gavazzi_em24` into the `custom_components` folder
in your Home Assistant configuration directory. Restart and configure as above.

## Energy dashboard

Select **Imported energy** and **Exported energy** for grid consumption and
return to grid only if this meter measures the grid connection. If it measures
a separate consumer, add it as an individual device instead. Avoid double
counting with other meters measuring the same connection. Energy counters are
reported in kWh. Total active power is signed: positive import, negative export.
The two net power sensors split this sign, not simultaneous per-phase flows.
The availability of tariff and export counters depends on the meter's application
mode. This integration does not change application modes or reset counters.
Verify meter direction and readings before using the data in automations.

## Compatibility and status

Target: recent Home Assistant Core versions (2025.1 or later). The Modbus TCP
client is validated against a simulated meter using standard-library tests.
Version 1.0.0 has not yet been tested on physical hardware or inside a running
Home Assistant instance. Validate readings against the meter/UCS software.
Some optional measurements may be unavailable depending on meter configuration.
The phase-sequence reading is meaningful for three-phase systems only.

Run the included protocol tests locally:
`python -m unittest discover -s tests -v`

The integration uses only Modbus function 04 and identifies the meter by model
code and serial number. A communication failure marks sensors unavailable.
Keep Modbus TCP on the local network; do not expose port 502 publicly.

## References

- [Carlo Gavazzi EM24-E1 Ethernet communication protocol](https://gavazzi.se/wp-content/uploads/2020/11/em24_e1_cp.pdf)
- [Home Assistant developer documentation](https://developers.home-assistant.io/)
- [HACS custom repositories](https://www.hacs.dev/docs/faq/custom_repositories/)
