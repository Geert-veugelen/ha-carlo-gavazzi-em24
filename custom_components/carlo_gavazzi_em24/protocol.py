"""Read-only EM24-E1 Modbus TCP protocol, independent of Home Assistant."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
import struct
from typing import Final

_LOGGER = logging.getLogger(__name__)
MODELS: Final = {
    1648: "EM24-E1-AV2 X",
    1649: "EM24-E1-AV2 PFA",
    1650: "EM24-E1-AV2 PFB",
    1651: "EM24-E1-AV5 X",
    1652: "EM24-E1-AV5 PFA",
    1653: "EM24-E1-AV5 PFB",
}
CORE_BLOCK = (0, 82)
EXTRA_BLOCKS = ((90, 2), (110, 14))
Scalar = float | int | str | None


class MeterError(Exception):
    """Connection or invalid protocol data."""


class UnsupportedMeter(MeterError):
    """Device does not identify as EM24-E1."""


class WrongMeter(MeterError):
    """Device serial number differs from configured serial."""


class ModbusException(MeterError):
    """Modbus exception from the meter."""

    def __init__(self, code: int):
        self.code = code
        super().__init__(f"Modbus exception 0x{code:02x}")


@dataclass(frozen=True)
class Identity:
    serial: str
    model: str
    firmware: str | None


@dataclass(frozen=True)
class Register:
    key: str
    address: int
    words: int
    divisor: int
    device_class: str | None
    unit: str | None
    state_class: str | None = "measurement"
    digits: int = 1
    nonnegative: bool = False
    enabled: bool = True
    unsigned: bool = False


def reg(key, address, device_class, unit, divisor=10, *, words=2,
        state_class="measurement", digits=1, nonnegative=False,
        enabled=True, unsigned=False):
    return Register(key, address, words, divisor, device_class, unit,
                    state_class, digits, nonnegative, enabled, unsigned)


def energy(key, address, reactive=False, *, enabled=True):
    return reg(key, address, "reactive_energy" if reactive else "energy",
               "kvarh" if reactive else "kWh", state_class="total_increasing",
               nonnegative=True, enabled=enabled)


REGISTERS = (
    *(reg(f"voltage_l{i}", 2*(i-1), "voltage", "V", nonnegative=True) for i in range(1,4)),
    *(reg(f"voltage_{label}", 6+2*i, "voltage", "V", nonnegative=True)
      for i,label in enumerate(("l1_l2","l2_l3","l3_l1"))),
    *(reg(f"current_l{i}", 12+2*(i-1), "current", "A", 1000, digits=3,
          nonnegative=True) for i in range(1,4)),
    *(reg(f"power_l{i}", 18+2*(i-1), "power", "W") for i in range(1,4)),
    *(reg(f"apparent_power_l{i}", 24+2*(i-1), "apparent_power", "VA",
          nonnegative=True) for i in range(1,4)),
    *(reg(f"reactive_power_l{i}", 30+2*(i-1), "reactive_power", "var") for i in range(1,4)),
    reg("voltage_ln_avg", 36, "voltage", "V", nonnegative=True),
    reg("voltage_ll_avg", 38, "voltage", "V", nonnegative=True),
    reg("power_total", 40, "power", "W"),
    reg("apparent_power_total", 42, "apparent_power", "VA", nonnegative=True),
    reg("reactive_power_total", 44, "reactive_power", "var"),
    *(reg(f"power_factor_l{i}", 46+i-1, "power_factor", None, 1000,
          words=1, digits=3) for i in range(1,4)),
    reg("power_factor_total", 49, "power_factor", None, 1000, words=1, digits=3),
    reg("phase_sequence", 50, "enum", None, 1, words=1, state_class=None, digits=0),
    reg("frequency", 51, "frequency", "Hz", words=1, unsigned=True, nonnegative=True),
    energy("energy_import", 52),
    energy("reactive_energy_import", 54, True),
    reg("power_demand", 56, "power", "W"),
    reg("power_demand_max", 58, "power", "W", state_class=None),
    energy("energy_partial", 60),
    energy("reactive_energy_partial", 62, True),
    *(energy(f"energy_l{i}", 64+2*(i-1)) for i in range(1,4)),
    *(energy(f"energy_tariff_{i}", 70+2*(i-1)) for i in range(1,5)),
    energy("energy_export", 78),
    energy("reactive_energy_export", 80, True),
    reg("operating_hours", 90, "duration", "h", 100,
        state_class="total_increasing", nonnegative=True, digits=2),
    *(energy(f"reactive_energy_tariff_{i}", 110+2*(i-1), True) for i in range(1,5)),
    reg("apparent_power_demand", 118, "apparent_power", "VA", nonnegative=True),
    reg("apparent_power_demand_max", 120, "apparent_power", "VA",
        state_class=None, nonnegative=True),
    reg("current_demand_max", 122, "current", "A", 1000,
        state_class=None, digits=3, nonnegative=True),
)
DERIVED = (
    reg("power_import", -1, "power", "W", nonnegative=True),
    reg("power_export", -1, "power", "W", nonnegative=True),
)


def decode_value(spec: Register, words: tuple[int, ...]) -> Scalar:
    """Decode low-word-first signed 32-bit or single-word register."""
    if len(words) != spec.words:
        raise MeterError("Incomplete register")
    if spec.words == 2:
        if words[1] == 0x7FFF:  # manufacturer overflow flag
            return None
        raw = words[0] | (words[1] << 16)
        if not spec.unsigned and raw & 0x80000000:
            raw -= 1 << 32
    else:
        raw = words[0]
        if raw == 0x7FFF and not spec.unsigned:
            return None
        if not spec.unsigned and raw & 0x8000:
            raw -= 1 << 16
    if spec.key == "phase_sequence":
        return {0: "normal", -1: "reverse"}.get(raw)
    if spec.nonnegative and raw < 0:
        return None
    if spec.device_class == "power_factor" and abs(raw) > 1000:
        return None
    return round(raw / spec.divisor, spec.digits)


def decode_block(start: int, words: tuple[int, ...]) -> dict[str, Scalar]:
    end = start + len(words)
    return {
        spec.key: decode_value(spec, words[spec.address-start:spec.address-start+spec.words])
        for spec in REGISTERS
        if start <= spec.address and spec.address+spec.words <= end
    }


def derive_power(values: dict[str, Scalar]) -> None:
    power = values.get("power_total")
    values["power_import"] = max(power, 0) if isinstance(power, (int, float)) else None
    values["power_export"] = max(-power, 0) if isinstance(power, (int, float)) else None


def decode_firmware(word: int) -> str:
    return f"{(word >> 12) & 15}.{(word >> 8) & 15}.{word & 255}"


class MeterClient:
    """One bounded, serialized TCP connection, with read-only requests."""

    def __init__(self, host: str, port: int = 502, unit: int = 1, *,
                 timeout: float = 3.0, expected_serial: str | None = None):
        self.host = host
        self.port = port
        self.unit = unit
        self.timeout = timeout
        self.expected_serial = expected_serial
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._transaction = 0
        self._lock = asyncio.Lock()
        self.identity: Identity | None = None
        self._unsupported_blocks: set[tuple[int,int]] = set()
        self._extra: dict[str, Scalar] = {}
        self._extra_at: float | None = None

    def _disconnect(self):
        writer = self._writer
        self._reader = self._writer = None
        self.identity = None
        self._extra_at = None
        self._extra.clear()
        if writer is not None:
            writer.close()
        return writer

    async def close(self):
        async with self._lock:
            writer = self._disconnect()
            if writer is not None:
                try:
                    async with asyncio.timeout(1):
                        await writer.wait_closed()
                except (OSError, TimeoutError):
                    pass

    async def _read(self, address: int, count: int) -> tuple[int, ...]:
        """Read input registers, validating all MBAP and PDU fields."""
        if not 1 <= count <= 125 or not 0 <= address <= 65536-count:
            raise ValueError("Invalid register range")
        reader, writer = self._reader, self._writer
        if reader is None or writer is None:
            raise MeterError("Not connected")
        self._transaction = (self._transaction + 1) & 0xFFFF
        transaction = self._transaction
        # MBAP: transaction, protocol=0, length=6, unit ID. FC04 only.
        request = struct.pack(">HHHBBHH", transaction, 0, 6, self.unit, 4, address, count)
        try:
            async with asyncio.timeout(self.timeout):
                writer.write(request)
                await writer.drain()
                header = await reader.readexactly(7)
                tid, protocol, length, unit = struct.unpack(">HHHB", header)
                if (tid != transaction or protocol != 0 or unit != self.unit
                        or not 2 <= length <= 254):
                    raise MeterError("Invalid Modbus TCP header")
                pdu = await reader.readexactly(length-1)
                if len(pdu) == 2 and pdu[0] == 0x84:
                    raise ModbusException(pdu[1])
                if len(pdu) != 2+2*count or pdu[0] != 4 or pdu[1] != 2*count:
                    raise MeterError("Invalid Modbus register response")
                return struct.unpack(f">{count}H", pdu[2:])
        except ModbusException:
            raise
        except (OSError, TimeoutError, asyncio.IncompleteReadError, MeterError) as err:
            self._disconnect()
            raise MeterError(f"Modbus read failed: {err}") from err
        except asyncio.CancelledError:
            self._disconnect()  # never reuse an in-flight transaction
            raise

    async def _connect_and_identify(self) -> Identity:
        if (self._writer is not None and not self._writer.is_closing()
                and self._reader is not None and not self._reader.at_eof()
                and self.identity is not None):
            return self.identity
        self._disconnect()
        self._unsupported_blocks.clear()
        try:
            async with asyncio.timeout(self.timeout):
                self._reader, self._writer = await asyncio.open_connection(self.host, self.port)
            code, = await self._read(0x000B, 1)
            if code not in MODELS:
                raise UnsupportedMeter(f"Unknown EM24-E1 model code: {code}")
            serial_words = await self._read(0x5000, 7)
            # Spec: 13 ASCII characters; the last register's low byte is unused.
            raw = struct.pack(">7H", *serial_words)[:13]
            try:
                serial = raw.decode("ascii").strip("\x00 ").upper()
            except UnicodeError as err:
                raise MeterError("Invalid serial number") from err
            if len(serial) != 13 or not serial.isalnum():
                raise MeterError("Invalid EM24-E1 serial number")
            if self.expected_serial is not None and serial != self.expected_serial:
                raise WrongMeter("The IP address points to a different meter")
            # Firmware is optional; unsupported firmware registers are non-fatal.
            firmware = None
            try:
                measurement, = await self._read(0x0302, 1)
                ethernet, = await self._read(0x0304, 1)
                firmware = f"{decode_firmware(measurement)} (Eth: {decode_firmware(ethernet)})"
            except ModbusException as err:
                if err.code not in (2, 3):
                    raise
            self.identity = Identity(serial, MODELS[code], firmware)
            return self.identity
        except (OSError, TimeoutError) as err:
            self._disconnect()
            raise MeterError(f"Unable to connect: {err}") from err
        except BaseException:
            self._disconnect()
            raise

    async def poll(self) -> tuple[Identity, dict[str, Scalar]]:
        async with self._lock:
            try:
                identity = await self._connect_and_identify()
                values = decode_block(0, await self._read(*CORE_BLOCK))
                # Additional lower-priority measurements are polled every minute.
                now = asyncio.get_running_loop().time()
                if self._extra_at is None or now-self._extra_at >= 60:
                    extra = {}
                    for block in EXTRA_BLOCKS:
                        if block in self._unsupported_blocks:
                            continue
                        try:
                            extra.update(decode_block(block[0], await self._read(*block)))
                        except ModbusException as err:
                            if err.code not in (2, 3):
                                raise
                            self._unsupported_blocks.add(block)
                            _LOGGER.debug("Optional EM24 block %s unavailable", block)
                    self._extra = extra
                    self._extra_at = now
                values.update(self._extra)
                derive_power(values)
                return identity, values
            except BaseException:
                self._disconnect()
                raise
