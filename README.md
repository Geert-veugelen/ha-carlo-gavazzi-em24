# Carlo Gavazzi EM24-E1 – Home Assistant

Version **1.1.0**. Local Home Assistant custom integration for Carlo Gavazzi
EM24-E1 **Ethernet** energy meters (AV2/AV5 X, PFA/PFB; model codes 1648–1653).

## Nederlands — installatie en update via HACS

1. Open HACS → menu met drie puntjes → **Aangepaste repositories**.
2. Voeg `https://github.com/Geert-veugelen/ha-carlo-gavazzi-em24` toe als **Integratie**.
3. Download (of update/herdownload) **Carlo Gavazzi EM24-E1** en herstart Home Assistant.
4. Bij een nieuwe installatie: **Instellingen → Apparaten & diensten → Integratie toevoegen**
   → **Carlo Gavazzi EM24-E1**. Vul het IP-adres van de meter zelf, poort (502), Modbus-adres
   (1) en uitleesinterval (standaard 5 seconden, 1–300 s) in.
5. Bij een bestaande installatie blijven apparaat/entiteits-ID's behouden. Open het menu
   van de integratie-ingang en kies **Opnieuw configureren** om instellingen te wijzigen.

HA Core **2025.6.0 of nieuwer** is vereist, vanwege de device class voor blindenergie.

### Bediening inschakelen

Standaard leest de integratie uitsluitend gegevens. Schakel in het configuratiescherm
(of via **Opnieuw configureren**) **Tariefkeuze en partiële reset toestaan** in om de
twee bedieningsentiteiten te activeren. Er wordt nooit automatisch een schrijfcommando
verstuurd bij installatie, herstart, uitlezen of herconfigureren.

| Bediening | Werking |
|---|---|
| Tarief kiezen (reset DMD) | Uitgeschakeld (0), Tarief 1, 2, 3 of 4. In modus C, F, G of H. |
| Partiële tellers resetten | Reset alleen de partiële actieve (kWh) en reactieve (kvarh) energietellers. In modus F, G of H. |

**Belangrijk:** volgens de fabrikant reset een wijziging van tarief alle DMD-tellers
(averaged demand en bijbehorende maxima). Er wordt niet geschreven als het gekozen
tarief al actief is. Het resetten van partiële tellers wist zowel de partiële kWh-
als de partiële kvarh-teller. De totale kWh-tellers worden daarbij niet gereset.
De resetknop stuurt het commando wanneer hij wordt ingedrukt: er is geen extra
bevestiging op het standaard HA-apparaatscherm. Gebruik desgewenst een dashboardknop
met een bevestigingsdialoog. Er is bewust geen knop om totale tellers, bedrijfsuren
of alle tellers te resetten. Zet bediening weer uit wanneer ze niet nodig is.

Bij een onzekere/ontbrekende schrijfbevestiging wordt niet automatisch opnieuw
geschreven. Controleer het actieve tarief of de partiële tellers voordat je opnieuw
bedient. Na een tariefkeuze wordt de waarde op de meter gecontroleerd. De partial
reset wordt via de Modbus-echo bevestigd; de tellers kunnen direct daarna alweer
oplopen. De meteridentiteit en toepasselijke applicatiemodus worden vóór bediening
gecontroleerd.

### Mogelijkheden

- 54 meetentiteiten: 52 fysieke registervariabelen en 2 berekende nettovermogens.
- 5 diagnostische sensoren: applicatiemodus A–H, meetsysteem, stand keuzeschakelaar,
  actief tarief en het ingestelde DMD-meetinterval (1–30 minuten, fabriekswaarde 15).
- 1 binaire communicatiesensor, plus 1 tariefkeuzelijst en 1 partial-resetknop.
  Samen 62 entiteiten; beschikbaarheid hangt af van configuratie en firmware.
- Spanning, stroom, actief/schijnbaar/blindvermogen, arbeidsfactor, frequentie en
  fasevolgorde; kWh/kvarh totalen, partiële teltotalen, tarieven 1–4, demand,
  maximum demand en bedrijfsuren.
- Eén apparaat per fysiek serienummer; meerdere meters, onafhankelijke polling.
- De belangrijkste metingen en het actuele tarief worden bij elk interval gelezen.
  Extra meetwaarden en applicatie/meetsysteem/selector/DMD-interval worden maximaal eenmaal
  per minuut gelezen, of bij het eerstvolgende hoofdinterval als dat langer is.
- Ongeldige waarden worden niet als 0 vervangen. Evident niet toepasselijke
  fase- en energiewaarden worden onbeschikbaar; nieuwe niet-relevante entiteiten
  worden standaard uitgeschakeld. Bij bestaande entiteiten blijven ID's en de
  gekozen registry-instellingen behouden. Als de opstelling verandert, kan het
  nodig zijn een eerder uitgeschakelde entiteit handmatig te activeren.
- Ontbrekende optionele statusregisters mogen de hoofdmetingen niet blokkeren
  bij een illegaal-registerantwoord. Bediening is dan niet beschikbaar.
- Geen YAML, cloudaccount, extra Python-pakketten of wijziging van de applicatiemodus.

### Energie-dashboard en Victron

Gebruik **Afgenomen energie** en **Teruggeleverde energie** als netverbruik en
netinjectie als de meter de netaansluiting meet en de modus afname/injectie
afzonderlijk registreert. Modus H biedt de uitgebreidste relevante
import/exportfuncties voor het X-model. In easy-connection toepassingen (A/B/C/D/G)
registreert de meter de afgenomen energieteller niet als zuivere directionele
afname; gebruik die niet als aparte netimport wanneer er teruglevering is.
De integratie verandert de modus nooit zelf.
Als deze meter al door Victron gebruikt wordt, verander de applicatiemodus of
het meetsysteem niet zomaar. Vermijd dubbel tellen met een Victron- of P1-meter
voor dezelfde aansluiting. De twee berekende vermogenssensoren splitsen het teken
van het totale actieve vermogen, niet gelijktijdige import en export per fase.

## English

Install or update via HACS **Custom repositories** (category Integration), then
restart Home Assistant. For manual installation, copy the folder
`custom_components/carlo_gavazzi_em24` into your configuration's
`custom_components` directory. Add the integration from Settings → Devices &
services; the IP is the meter's own address, TCP port defaults to 502 and unit ID
to 1. Configure each meter independently. HA Core 2025.6 or newer is required.

Version 1.1.0 creates 54 measurement sensors (52 register values, two derived net
power values), five diagnostic sensors (including actual DMD interval), a connectivity binary sensor, a tariff
select and a partial-reset button. The two controls are unavailable until
explicitly enabled during setup or **Reconfigure**. They never write on startup,
polling, or reconfiguration. Application modes C/F/G/H support tariff selection;
F/G/H support partial reset. A tariff change resets all demand counters, so an
unchanged tariff is not written. Partial reset clears both partial kWh/kvarh
counters, not total energy counters. There is no confirmation dialog on the
standard button entity; it executes on press. The only approved write commands
are FC06 address 0x1201 with value 0x5A00–0x5A04 and 0x4004 with value 1.
No full/total reset, network settings or measurement mode writes are implemented.
The tariff value is read back. The partial reset command is acknowledged by the
FC06 echo; the counters may start increasing immediately. An unconfirmed write
is not automatically retried; inspect the real meter before attempting again.

Energy dashboard: use imported/exported energy only when the meter is configured
for directional energy reporting and measures that grid connection. Easy
connection modes (A/B/C/D/G) do not provide a separate directional import
total; mode H offers the fullest suitable data for AV2/AV5 X. Verify physical
direction and readings. Do not double-count other meters. Net power sensors
split signed total power (not concurrent phase flows).

## Test status

23 standard-library simulated Modbus TCP tests pass, including write gating,
exact allowed commands, tariff readback, unchanged-tariff suppression, partial
reset preserving total energy and demand, wrong mode/serial, malformed/lost
response, no automatic write retries, irrelevant phase data, and reconnection.
Python source and translation files are validated. The integration itself
has not yet been run in a real Home Assistant instance or with a physical
EM24-E1 meter. Validate live readings and check the actual meter after each
first control action. Keep TCP 502 local; never expose it publicly.

Run tests from the repository root:

```bash
python -m unittest discover -s tests -v
```

## References

- [Carlo Gavazzi EM24-E1 Ethernet communication protocol rev. 1.3](https://gavazzi.se/wp-content/uploads/2020/11/em24_e1_cp.pdf) — §2.3 measurements, §2.4.4/2.4.5 status, §2.4.6 tariff (and DMD reset side effect), §2.5.1 partial reset.
- [Carlo Gavazzi EM24-E1 user manual](https://www.gavazziautomation.com/fileadmin/docs/pim/MANUALS/ENG/EM24_E1_IM_USE.pdf)
- [Home Assistant 2025.6 release notes](https://www.home-assistant.io/blog/2025/06/11/release-20256/)
- [HACS custom repositories](https://www.hacs.dev/docs/faq/custom_repositories/)
