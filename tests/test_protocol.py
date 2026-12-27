"""Standard-library tests with a simulated Modbus TCP meter."""
import asyncio
import importlib.util
from pathlib import Path
import struct
import sys
import unittest

# Load only protocol.py without adding the platform directory to sys.path:
# its select.py must not shadow the Python standard-library select module.
module_path = Path(__file__).resolve().parents[1] / "custom_components" / "carlo_gavazzi_em24" / "protocol.py"
module_spec = importlib.util.spec_from_file_location("protocol", module_path)
module = importlib.util.module_from_spec(module_spec)
sys.modules["protocol"] = module
module_spec.loader.exec_module(module)
from protocol import (
    CORE_BLOCK, EXTRA_BLOCKS, REGISTERS, DERIVED, MeterClient, MeterError,
    UnsupportedMeter, WrongMeter, ControlError, decode_value, decode_block, derive_power,
    TARIFF_REGISTER, PARTIAL_RESET_REGISTER, APPLICATION_REGISTER, SYSTEM_REGISTER, SELECTOR_REGISTER, DMD_INTERVAL_REGISTER,
)

SPECS = {s.key:s for s in REGISTERS}


def put32(words, address, value):
    u = value & 0xFFFFFFFF
    words[address] = u & 0xFFFF
    words[address+1] = u >> 16


class Model:
    def __init__(self):
        self.code = 1648
        self.serial = "TEST000000001"
        self.core = [0]*82
        self.extra = [0]*14
        put32(self.core, 0, 2301)
        put32(self.core, 12, 12345)
        put32(self.core, 18, -12500)
        put32(self.core, 40, -1234567)
        self.core[46] = (-923) & 0xFFFF
        self.core[50] = 0xFFFF
        self.core[51] = 501
        put32(self.core, 52, 543210)
        put32(self.core, 78, 12345)
        self.requests = []
        self.connections = 0
        self.writers = set()
        self.wrong_tid = False
        self.truncate = False
        self.delay = False
        self.unsupported_extra = False
        self.unsupported_status = False
        self.application = 7  # H
        self.system = 0       # 3P.n
        self.selector = 3     # locked; partial reset still allowed
        self.tariff = 1
        self.dmd_interval = 15
        self.drop_write_reply = False
        self.bad_write_echo = False
        self.ignore_tariff = False
        put32(self.core, 60, 321)
        put32(self.core, 62, 654)
        put32(self.core, 56, 1111)
        put32(self.core, 58, 2222)

    async def serve(self, reader, writer):
        self.connections += 1
        self.writers.add(writer)
        try:
            while True:
                header = await reader.readexactly(7)
                tid, protocol, length, unit = struct.unpack(">HHHB", header)
                request = await reader.readexactly(length-1)
                fc, address, count = struct.unpack(">BHH", request)
                self.requests.append((unit, fc, address, count))
                assert protocol == 0 and fc in (4, 6)
                if self.delay:
                    await asyncio.sleep(.2)
                if fc == 6:
                    if address == TARIFF_REGISTER and 0x5A00 <= count <= 0x5A04:
                        new = count & 0xFF
                        if not self.ignore_tariff and new != self.tariff:
                            self.tariff = new
                            put32(self.core, 56, 0)
                            put32(self.core, 58, 0)
                    elif address == PARTIAL_RESET_REGISTER and count == 1:
                        put32(self.core, 60, 0)
                        put32(self.core, 62, 0)
                    else:
                        raise AssertionError(f"Forbidden write {address:04x} {count:04x}")
                    if self.drop_write_reply:
                        return
                    pdu = struct.pack(">BHH", 6, address, count ^ int(self.bad_write_echo))
                    response = struct.pack(">HHHB", tid, 0, len(pdu)+1, unit) + pdu
                    writer.write(response); await writer.drain()
                    continue
                if (address, count) == (11,1):
                    words = [self.code]
                elif (address,count) == (0x5000,7):
                    words = struct.unpack(">7H",(self.serial+"\x00").encode())
                elif (address,count) == (0x0302,1):
                    words = [0x1100]
                elif (address,count) == (0x0304,1):
                    words = [0x1800]
                elif (address,count) == CORE_BLOCK:
                    words = self.core
                elif (address,count) == (90,2) and not self.unsupported_extra:
                    words = [1250,0]
                elif (address,count) == (110,14) and not self.unsupported_extra:
                    words = self.extra
                elif (address,count) == (DMD_INTERVAL_REGISTER,2) and not self.unsupported_status:
                    words = [self.dmd_interval & 0xFFFF, self.dmd_interval >> 16]
                elif count == 1 and not self.unsupported_status and address in (
                    APPLICATION_REGISTER, SYSTEM_REGISTER, SELECTOR_REGISTER, DMD_INTERVAL_REGISTER, TARIFF_REGISTER
                ):
                    words = [{APPLICATION_REGISTER:self.application,
                              SYSTEM_REGISTER:self.system,
                              SELECTOR_REGISTER:self.selector,
                              TARIFF_REGISTER:self.tariff}[address]]
                else:
                    words = None
                if words is None:
                    pdu = bytes([0x84,2])
                else:
                    pdu = bytes([4,len(words)*2])+struct.pack(f">{len(words)}H", *words)
                response = struct.pack(">HHHB",tid+(1 if self.wrong_tid else 0),0,len(pdu)+1,unit)+pdu
                if self.truncate:
                    writer.write(response[:8]); await writer.drain(); return
                # Deliberately fragment responses to exercise readexactly.
                writer.write(response[:5]); await writer.drain()
                await asyncio.sleep(0)
                writer.write(response[5:]); await writer.drain()
        except (asyncio.IncompleteReadError, OSError):
            pass
        finally:
            self.writers.discard(writer)
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass


class RegisterTests(unittest.TestCase):
    def test_decode_signed_and_word_order(self):
        self.assertEqual(decode_value(SPECS["power_total"],(0x5678,0x1234)),30541989.6)
        self.assertEqual(decode_value(SPECS["power_total"],(0xFF9C,0xFFFF)),-10)
        self.assertEqual(decode_value(SPECS["power_factor_total"],(0xFC18,)),-1)
        self.assertEqual(decode_value(SPECS["frequency"],(500,)),50)
        self.assertEqual(decode_value(SPECS["phase_sequence"],(0xFFFF,)),"reverse")

    def test_invalid_values_not_zero(self):
        self.assertIsNone(decode_value(SPECS["power_total"],(1,0x7FFF)))
        self.assertIsNone(decode_value(SPECS["energy_import"],(0xFFFF,0xFFFF)))
        self.assertIsNone(decode_value(SPECS["power_factor_l1"],(1234,)))
        self.assertIsNone(decode_value(SPECS["phase_sequence"],(2,)))
        self.assertIsNone(decode_value(SPECS["frequency"],(0x7FFF,)))
        data={"power_total":None}; derive_power(data)
        self.assertIsNone(data["power_import"])
        self.assertIsNone(data["power_export"])

    def test_every_register_is_covered_and_unique(self):
        found=set()
        for start,count in (CORE_BLOCK,*EXTRA_BLOCKS):
            block=set(decode_block(start,tuple([0]*count)))
            self.assertFalse(found & block)
            found |= block
        self.assertEqual(found,set(SPECS))
        self.assertEqual(len(REGISTERS),len(SPECS))
        self.assertEqual(len({s.key for s in (*REGISTERS,*DERIVED)}),54)


class NetworkTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.model = Model()
        self.server = await asyncio.start_server(self.model.serve,"127.0.0.1",0)
        self.port = self.server.sockets[0].getsockname()[1]
        self.client = MeterClient("127.0.0.1",self.port,1,timeout=.1,
                                  expected_serial=self.model.serial)

    async def asyncTearDown(self):
        await self.client.close()
        for writer in self.model.writers.copy():
            writer.close()
        self.server.close()
        await self.server.wait_closed()

    async def test_complete_poll_and_fast_refresh(self):
        identity, data = await self.client.poll()
        self.assertEqual(identity.model,"EM24-E1-AV2 X")
        self.assertEqual(identity.serial,"TEST000000001")
        self.assertEqual(identity.firmware,"1.1.0 (Eth: 1.8.0)")
        self.assertEqual(len(data),59)
        self.assertEqual(data["dmd_interval"],15)
        self.assertEqual(data["application_mode"],"h")
        self.assertEqual(data["measuring_system"],"3pn")
        self.assertEqual(data["front_selector"],"locked")
        self.assertEqual(data["active_tariff"],"tariff_1")
        self.assertEqual(data["voltage_l1"],230.1)
        self.assertEqual(data["current_l1"],12.345)
        self.assertEqual(data["power_l1"],-1250)
        self.assertEqual(data["power_total"],-123456.7)
        self.assertEqual(data["power_factor_l1"],-.923)
        self.assertEqual(data["frequency"],50.1)
        self.assertEqual(data["phase_sequence"],"reverse")
        self.assertEqual(data["energy_import"],54321)
        self.assertEqual(data["energy_export"],1234.5)
        self.assertEqual(data["operating_hours"],12.5)
        self.assertEqual(data["power_import"],0)
        self.assertEqual(data["power_export"],123456.7)
        self.assertEqual(len(self.model.requests),12)
        put32(self.model.core,40,7250)
        _, data = await self.client.poll()
        self.assertEqual(data["power_import"],725)
        self.assertEqual(data["power_export"],0)
        self.assertEqual(len(self.model.requests),14)
        self.assertEqual(self.model.connections,1)
        self.assertTrue(all(r[1]==4 for r in self.model.requests))

    async def test_unsupported_optional_registers(self):
        self.model.unsupported_extra=True
        _, data = await self.client.poll()
        self.assertEqual(data["energy_import"],54321)
        self.assertNotIn("operating_hours",data)
        self.assertNotIn("reactive_energy_tariff_1",data)
        _, data = await self.client.poll()
        self.assertEqual(len(self.model.requests),14)

    async def test_wrong_device(self):
        self.model.code=999
        with self.assertRaises(UnsupportedMeter):
            await self.client.poll()
        self.model.code=1648
        self.model.serial="TEST000000002"
        with self.assertRaises(WrongMeter):
            await self.client.poll()

    async def test_wrong_transaction_and_recovery(self):
        self.model.wrong_tid=True
        with self.assertRaises(MeterError):
            await self.client.poll()
        self.model.wrong_tid=False
        _, data=await self.client.poll()
        self.assertEqual(data["frequency"],50.1)
        self.assertEqual(self.model.connections,2)

    async def test_timeout_and_recovery(self):
        self.model.delay=True
        with self.assertRaises(MeterError):
            await self.client.poll()
        self.model.delay=False
        _, data=await self.client.poll()
        self.assertEqual(data["energy_export"],1234.5)

    async def test_truncated_response(self):
        self.model.truncate=True
        with self.assertRaises(MeterError):
            await self.client.poll()
        self.model.truncate=False
        _, data=await self.client.poll()
        self.assertEqual(data["voltage_l1"],230.1)

    async def test_concurrent_polls_serialized(self):
        results=await asyncio.gather(self.client.poll(),self.client.poll())
        self.assertEqual(results[0],results[1])
        self.assertEqual(self.model.connections,1)
        self.assertEqual(len(self.model.requests),14)


    def writes(self):
        return [(address, value) for _, fc, address, value in self.model.requests if fc == 6]

    async def test_control_disabled_never_writes(self):
        await self.client.poll()
        with self.assertRaises(ControlError):
            await self.client.set_tariff(2)
        with self.assertRaises(ControlError):
            await self.client.reset_partial()
        self.assertEqual(self.writes(), [])

    async def test_tariff_selection_readback_and_same_value_no_write(self):
        self.client.allow_controls = True
        await self.client.set_tariff(1)
        self.assertEqual(self.writes(), [])
        await self.client.set_tariff(4)
        self.assertEqual(self.writes(), [(TARIFF_REGISTER, 0x5A04)])
        _, data = await self.client.poll()
        self.assertEqual(data["active_tariff"], "tariff_4")
        self.assertEqual(data["power_demand"], 0)
        self.assertEqual(data["energy_import"], 54321)
        await self.client.set_tariff(0)
        self.assertEqual(self.writes()[-1], (TARIFF_REGISTER, 0x5A00))

    async def test_partial_reset_does_not_touch_totals_tariffs_or_demand(self):
        self.client.allow_controls = True
        _, before = await self.client.poll()
        self.assertGreater(before["energy_partial"], 0)
        await self.client.reset_partial()
        _, after = await self.client.poll()
        self.assertEqual(self.writes(), [(PARTIAL_RESET_REGISTER, 1)])
        self.assertEqual(after["energy_partial"], 0)
        self.assertEqual(after["reactive_energy_partial"], 0)
        for key in ("energy_import", "energy_export", "energy_tariff_1",
                    "power_demand", "power_demand_max", "active_tariff"):
            self.assertEqual(after[key], before[key])

    async def test_invalid_tariff_and_forbidden_writes(self):
        self.client.allow_controls = True
        await self.client.poll()
        for bad in (-1, 5, True, 2.5):
            with self.assertRaises(ControlError):
                await self.client.set_tariff(bad)
        for register,value in [(0x4001,1),(0x4003,1),(0x4002,1),
                               (0x4005,1),(TARIFF_REGISTER,2),(PARTIAL_RESET_REGISTER,2)]:
            with self.assertRaises(ControlError):
                await self.client._write_single(register,value)
        self.assertEqual(self.writes(), [])

    async def test_dmd_interval_read_only_and_range(self):
        self.model.dmd_interval = 20
        _, data = await self.client.poll()
        self.assertEqual(data["dmd_interval"],20)
        await self.client.close()
        self.model.dmd_interval = 65551
        _, data = await self.client.poll()
        self.assertIsNone(data["dmd_interval"])
        self.assertEqual(self.writes(), [])

    async def test_wrong_mode_prevents_controls(self):
        self.client.allow_controls = True
        self.model.application = 0
        with self.assertRaises(ControlError):
            await self.client.set_tariff(2)
        with self.assertRaises(ControlError):
            await self.client.reset_partial()
        self.assertEqual(self.writes(), [])

    async def test_missing_status_is_optional_but_blocks_writes(self):
        self.client.allow_controls = True
        self.model.unsupported_status = True
        _, data = await self.client.poll()
        self.assertEqual(data["energy_import"], 54321)
        self.assertIsNone(data["application_mode"])
        self.assertIsNone(data["active_tariff"])
        self.assertIsNone(data["dmd_interval"])
        with self.assertRaises(ControlError):
            await self.client.set_tariff(2)
        with self.assertRaises(ControlError):
            await self.client.reset_partial()
        self.assertEqual(self.writes(), [])

    async def test_phase_and_easy_connection_filtering(self):
        self.model.system = 3
        self.model.application = 0
        _, data = await self.client.poll()
        for key in ("phase_sequence", "power_l2", "voltage_l3",
                    "voltage_l1_l2","energy_export","power_import",
                    "energy_partial","reactive_energy_partial"):
            self.assertIsNone(data[key], key)
        self.assertEqual(data["voltage_l1"],230.1)
        self.assertEqual(data["energy_import"],54321)

    async def test_lost_write_reply_is_not_retried(self):
        self.client.allow_controls = True
        self.model.drop_write_reply = True
        with self.assertRaises(ControlError):
            await self.client.reset_partial()
        self.assertEqual(self.writes(), [(PARTIAL_RESET_REGISTER,1)])
        self.model.drop_write_reply = False
        _, data = await self.client.poll()
        self.assertEqual(data["energy_partial"],0)
        self.assertEqual(len(self.writes()),1)

    async def test_wrong_write_echo_is_rejected(self):
        self.client.allow_controls = True
        self.model.bad_write_echo = True
        with self.assertRaises(ControlError):
            await self.client.set_tariff(2)
        self.assertEqual(len(self.writes()),1)

    async def test_tariff_readback_mismatch_is_rejected(self):
        self.client.allow_controls = True
        self.model.ignore_tariff = True
        with self.assertRaises(ControlError):
            await self.client.set_tariff(2)
        self.assertEqual(len(self.writes()),1)

    async def test_wrong_serial_blocks_writes(self):
        self.client.allow_controls = True
        self.model.serial = "TEST000000002"
        with self.assertRaises(WrongMeter):
            await self.client.reset_partial()
        self.assertEqual(self.writes(), [])

    async def test_concurrent_control_and_poll_serialized(self):
        self.client.allow_controls = True
        await asyncio.gather(self.client.poll(), self.client.set_tariff(2),
                             self.client.reset_partial())
        _, data = await self.client.poll()
        self.assertEqual(data["active_tariff"],"tariff_2")
        self.assertEqual(data["energy_partial"],0)
        self.assertEqual(self.writes(), [(TARIFF_REGISTER,0x5A02),(PARTIAL_RESET_REGISTER,1)])


if __name__=="__main__":
    unittest.main()
