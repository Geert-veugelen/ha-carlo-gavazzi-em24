"""EM24-E1 Modbus TCP protocol with two explicitly gated write commands."""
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
APPLICATION_REGISTER = 0xA000
SYSTEM_REGISTER = 0x1002
DMD_INTERVAL_REGISTER = 0x1010
SELECTOR_REGISTER = 0xA100
TARIFF_REGISTER = 0x1201
PARTIAL_RESET_REGISTER = 0x4004
APPLICATIONS = tuple("abcdefgh")
SYSTEMS = ("3pn", "3p1", "2p", "1p", "3p")
SELECTOR_POSITIONS = ("kvarh", "position_2", "position_1", "locked")
TARIFFS = ("disabled", "tariff_1", "tariff_2", "tariff_3", "tariff_4")
TARIFF_APPLICATIONS = frozenset(("c", "f", "g", "h"))
PARTIAL_APPLICATIONS = frozenset(("f", "g", "h"))
STATUS_REGISTERS = (
    ("application_mode", APPLICATION_REGISTER, APPLICATIONS),
    ("measuring_system", SYSTEM_REGISTER, SYSTEMS),
    ("front_selector", SELECTOR_REGISTER, SELECTOR_POSITIONS),
)
STATUS_OPTIONS = {key: options for key, _, options in STATUS_REGISTERS}
STATUS_OPTIONS["active_tariff"] = TARIFFS
Scalar = float | int | str | None


class MeterError(Exception):
    """Connection or invalid protocol data."""


class UnsupportedMeter(MeterError):
    """Device does not identify as EM24-E1."""


class WrongMeter(MeterError):
    """Device serial number differs from configured serial."""


class ControlError(MeterError):
    """Control request is not allowed or could not be verified."""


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
        if raw == 0x7FFF:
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


def relevant_measurement(key: str, values: dict[str, Scalar]) -> bool:
    """Conservative filtering; never replace counters with synthetic zeroes."""
    system = values.get("measuring_system")
    mode = values.get("application_mode")
    if system in ("1p", "2p"):
        if key == "phase_sequence":
            return False
        if key.endswith("_l3") or key in ("voltage_l2_l3", "voltage_l3_l1"):
            return False
        if system == "1p" and (key.endswith("_l2") or key in
                                ("voltage_l1_l2", "voltage_ll_avg")):
            return False
    if mode in ("a", "b", "c", "d", "g") and key == "energy_export":
        # These applications do not document a separate active export total.
        return False
    if mode in ("a", "b", "c", "d", "g") and key in ("power_import", "power_export"):
        return False  # easy-connection mode is not reliable for directional accounting
    if mode is not None and mode not in PARTIAL_APPLICATIONS and key in (
            "energy_partial", "reactive_energy_partial"):
        return False
    return True


def decode_firmware(word: int) -> str:
    return f"{(word >> 12) & 15}.{(word >> 8) & 15}.{word & 255}"


class MeterClient:
    """One bounded, serialized TCP connection; writes are opt-in and allowlisted."""

    def __init__(self, host: str, port: int = 502, unit: int = 1, *,
                 timeout: float = 3.0, expected_serial: str | None = None,
                 allow_controls: bool = False):
        self.host = host
        self.port = port
        self.unit = unit
        self.timeout = timeout
        self.expected_serial = expected_serial
        self.allow_controls = allow_controls
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._transaction = 0
        self._lock = asyncio.Lock()
        self.identity: Identity | None = None
        self._unsupported_blocks: set[tuple[int,int]] = set()
        self._extra: dict[str, Scalar] = {}
        self._extra_at: float | None = None
        self._unsupported_status: set[int] = set()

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

    async def _exchange(self, function: int, address: int, parameter: int) -> bytes:
        """Exchange a single Modbus TCP request, validating MBAP and function."""
        reader, writer = self._reader, self._writer
        if reader is None or writer is None:
            raise MeterError("Not connected")
        self._transaction = (self._transaction + 1) & 0xFFFF
        transaction = self._transaction
        request = struct.pack(">HHHBBHH", transaction, 0, 6, self.unit,
                              function, address, parameter)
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
                if len(pdu) == 2 and pdu[0] == (function | 0x80):
                    raise ModbusException(pdu[1])
                if pdu[0] != function:
                    raise MeterError("Invalid Modbus function response")
                return pdu
        except ModbusException:
            raise
        except (OSError, TimeoutError, asyncio.IncompleteReadError, MeterError) as err:
            self._disconnect()
            raise MeterError(f"Modbus request failed: {err}") from err
        except asyncio.CancelledError:
            self._disconnect()
            raise

    async def _read(self, address: int, count: int) -> tuple[int, ...]:
        """FC04 read input registers."""
        if not 1 <= count <= 125 or not 0 <= address <= 65536-count:
            raise ValueError("Invalid register range")
        pdu = await self._exchange(4, address, count)
        if len(pdu) != 2+2*count or pdu[1] != 2*count:
            self._disconnect()
            raise MeterError("Invalid Modbus register response")
        return struct.unpack(f">{count}H", pdu[2:])

    async def _write_single(self, address: int, value: int) -> None:
        """FC06: deliberately allow ONLY tariff selection and partial reset."""
        if not self.allow_controls or not self.expected_serial:
            raise ControlError("Controls disabled")
        allowed = ((address == TARIFF_REGISTER and 0x5A00 <= value <= 0x5A04)
                   or (address == PARTIAL_RESET_REGISTER and value == 1))
        if not allowed:
            raise ControlError("Register/value not approved for writing")
        if self.identity is None or self.identity.serial != self.expected_serial:
            raise ControlError("Meter identity not verified")
        # Never retry writes: a lost response may mean the write was executed.
        try:
            pdu = await self._exchange(6, address, value)
            if pdu != struct.pack(">BHH", 6, address, value):
                self._disconnect()
                raise MeterError("Write echo did not match request")
        except MeterError as err:
            self._disconnect()
            raise ControlError("Write not confirmed; check meter before retrying") from err

    async def _read_status(self, address: int, options: tuple[str, ...]) -> str | None:
        """Optional status: illegal address/value means unsupported, not zero."""
        if address in self._unsupported_status:
            return None
        try:
            value, = await self._read(address, 1)
        except ModbusException as err:
            if err.code not in (2, 3):
                raise
            self._unsupported_status.add(address)
            return None
        return options[value] if value < len(options) else None

    async def _read_dmd_interval(self) -> int | None:
        """Configured interval in minutes (UINT32, low word first, 1–30)."""
        if DMD_INTERVAL_REGISTER in self._unsupported_status:
            return None
        try:
            low, high = await self._read(DMD_INTERVAL_REGISTER, 2)
        except ModbusException as err:
            if err.code not in (2, 3):
                raise
            self._unsupported_status.add(DMD_INTERVAL_REGISTER)
            return None
        minutes = low | (high << 16)
        return minutes if 1 <= minutes <= 30 else None

    async def set_tariff(self, tariff: int) -> None:
        """Explicit tariff 0–4; changing tariff resets DMD counters per the manual."""
        if type(tariff) is not int or not 0 <= tariff <= 4:
            raise ControlError("Invalid tariff")
        if not self.allow_controls or not self.expected_serial:
            raise ControlError("Controls disabled")
        async with self._lock:
            try:
                await self._connect_and_identify()
                mode = await self._read_status(APPLICATION_REGISTER, APPLICATIONS)
                current = await self._read_status(TARIFF_REGISTER, TARIFFS)
                if mode not in TARIFF_APPLICATIONS or current is None:
                    raise ControlError("Tariff unavailable in current application")
                if current == TARIFFS[tariff]:
                    return  # do not reset demand for an unchanged tariff
                await self._write_single(TARIFF_REGISTER, 0x5A00 | tariff)
                actual = await self._read_status(TARIFF_REGISTER, TARIFFS)
                if actual != TARIFFS[tariff]:
                    raise ControlError("Meter did not confirm requested tariff")
                self._extra_at = None
            except BaseException:
                self._disconnect()
                raise

    async def reset_partial(self) -> None:
        """Reset partial active and reactive counters only (no total reset)."""
        if not self.allow_controls or not self.expected_serial:
            raise ControlError("Controls disabled")
        async with self._lock:
            try:
                await self._connect_and_identify()
                mode = await self._read_status(APPLICATION_REGISTER, APPLICATIONS)
                if mode not in PARTIAL_APPLICATIONS:
                    raise ControlError("Partial counters unavailable in current application")
                await self._write_single(PARTIAL_RESET_REGISTER, 1)
                # The command register always reads zero, so the FC06 echo is the
                # acknowledgement. Counters can increase again immediately.
                self._extra_at = None
            except BaseException:
                self._disconnect()
                raise

    async def _connect_and_identify(self) -> Identity:
        if (self._writer is not None and not self._writer.is_closing()
                and self._reader is not None and not self._reader.at_eof()
                and self.identity is not None):
            return self.identity
        self._disconnect()
        self._unsupported_blocks.clear()
        self._unsupported_status.clear()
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
                    for key, address, options in STATUS_REGISTERS:
                        extra[key] = await self._read_status(address, options)
                    extra["dmd_interval"] = await self._read_dmd_interval()
                    self._extra = extra
                    self._extra_at = now
                values.update(self._extra)
                values["active_tariff"] = await self._read_status(TARIFF_REGISTER, TARIFFS)
                derive_power(values)
                for key in (*[spec.key for spec in REGISTERS], *[spec.key for spec in DERIVED]):
                    if not relevant_measurement(key, values):
                        values[key] = None
                return identity, values
            except BaseException:
                self._disconnect()
                raise
