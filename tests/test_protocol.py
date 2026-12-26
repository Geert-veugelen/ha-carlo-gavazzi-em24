"""Standard-library tests with a simulated Modbus TCP meter."""
import asyncio
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] /
                       "custom_components" / "carlo_gavazzi_em24"))
from protocol import (
    CORE_BLOCK, EXTRA_BLOCKS, REGISTERS, DERIVED, MeterClient, MeterError,
    UnsupportedMeter, WrongMeter, decode_value, decode_block, derive_power,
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
                assert protocol == 0 and fc == 4  # any write request fails the test
                if self.delay:
                    await asyncio.sleep(.2)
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
        self.assertEqual(len(data),54)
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
        self.assertEqual(len(self.model.requests),7)
        put32(self.model.core,40,7250)
        _, data = await self.client.poll()
        self.assertEqual(data["power_import"],725)
        self.assertEqual(data["power_export"],0)
        self.assertEqual(len(self.model.requests),8)
        self.assertEqual(self.model.connections,1)
        self.assertTrue(all(r[1]==4 for r in self.model.requests))

    async def test_unsupported_optional_registers(self):
        self.model.unsupported_extra=True
        _, data = await self.client.poll()
        self.assertEqual(data["energy_import"],54321)
        self.assertNotIn("operating_hours",data)
        self.assertNotIn("reactive_energy_tariff_1",data)
        _, data = await self.client.poll()
        self.assertEqual(len(self.model.requests),8)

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
        self.assertEqual(len(self.model.requests),8)


if __name__=="__main__":
    unittest.main()
