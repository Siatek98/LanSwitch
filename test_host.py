"""Host regressions and optional cross-language TLS check with a built Go test binary."""
import asyncio
import json
import os
from pathlib import Path
import select
import ssl
import subprocess
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, Mock, patch
import server

class HostTests(unittest.TestCase):
    def setUp(self):
        path=tempfile.TemporaryDirectory()
        self.addCleanup(path.cleanup)
        self.tmp=Path(path.name)
        conf=patch.object(server,"CONF",self.tmp);conf.start();self.addCleanup(conf.stop)
        self.hub=server.Hub({"trusted":{},"trigger":None})
        self.hub.desktop_unlocked=True
        self.hub.inputs=Mock()
        self.hub.inputs.grab.return_value=True

    def test_enrollment_requires_code_and_consumes_it(self):
        h=self.hub
        self.assertEqual(h.authenticate("a"*64,"laptop","")[0],"PAIR")
        h.pair()
        self.assertEqual(h.authenticate("a"*64,"laptop","x")[0],"WRONG")
        ok,ident=h.authenticate("a"*64,"laptop",h.code)
        self.assertEqual(ok,"OK")
        self.assertNotIn("a"*64,(self.tmp/"settings.json").read_text())
        self.assertEqual(h.authenticate("a"*64,"laptop",""),("OK",ident))
        self.assertEqual(h.authenticate("b"*64,"other",h.code)[0],"EXPIRED")

    def test_offline_local_and_full_release(self):
        h=self.hub;h.switch()
        self.assertFalse(h.active)
        h.selected="abc";h.peers["abc"]=Mock();h.config["trusted"]["abc"]="Laptop"
        h.switch();self.assertTrue(h.active)
        h.local();self.assertFalse(h.active)
        h.inputs.grab.assert_called_with(False)
        h.peers["abc"].write.assert_called_with(server.FRAME.pack(server.CONTROL,server.RESET,0))
        h.desktop_unlocked=False;h.switch();self.assertFalse(h.active)

    def test_switch_only_on_release_and_do_not_forward_it(self):
        h=Mock();h.active=True;h.config={"trigger":"key:275"}
        with patch("server.asyncio.get_running_loop"):
            i=server.Inputs(h,server.DEFAULT_USB)
        i.held[3]=set();i.pending[3]=bytearray()
        for v in (1,2,0):i.event(3,1,275,v)
        h.switch.assert_called_once();h.send.assert_not_called()

    def test_super_scroll_lock_toggles_monitor_not_control(self):
        h=Mock();h.active=True;h.config={"trigger":None}
        with patch("server.asyncio.get_running_loop"):
            i=server.Inputs(h,server.DEFAULT_USB)
        i.held[3]=set();i.pending[3]=bytearray()
        i.event(3,1,125,1)
        for v in (1,2,0):i.event(3,1,server.SCROLL_LOCK,v)
        i.event(3,1,125,0)
        h.monitor.assert_called_once();h.switch.assert_not_called();h.mask_super.assert_called_once()
        for v in (1,0):i.event(3,1,server.SCROLL_LOCK,v)
        h.switch.assert_called_once();h.monitor.assert_called_once()

    def test_monitor_toggle_moves_control_with_picture(self):
        h=self.hub;h.selected="abc";h.peers["abc"]=Mock();h.monitors.add("abc");h.config["trusted"]["abc"]="Laptop"
        h.inputs.held={}
        proc=Mock();proc.wait=AsyncMock(return_value=0)
        with patch("server.asyncio.create_subprocess_exec",AsyncMock(return_value=proc)):
            asyncio.run(h.toggle_monitor())
        self.assertTrue(h.active);h.peers["abc"].write.assert_not_called()
        proc.wait=AsyncMock(return_value=3)
        settings=self.tmp/"monitor.json";settings.write_text('{"linux_input":"0x10"}')
        with patch("server.asyncio.create_subprocess_exec",AsyncMock(return_value=proc)),patch.object(server,"MONITOR_SETTINGS",settings):
            asyncio.run(h.toggle_monitor())
        self.assertFalse(h.active)
        h.peers["abc"].write.assert_called_with(server.FRAME.pack(server.CONTROL,server.MONITOR,0x10))

    def test_raw_hold_cannot_learn_or_retrigger(self):
        with patch("server.asyncio.get_running_loop"):
            i=server.Inputs(self.hub,server.DEFAULT_USB)
        clock=[0]
        with patch("server.time.monotonic",side_effect=lambda:clock[0]):
            i.start_learning()
            for n in range(12):
                clock[0]=1+n*.1;i.raw(b"\x02\x31")
            self.assertIsNotNone(i.learn)
            clock[0]=3;i.raw(b"\x02\x31")
            self.assertIsNone(i.learn)
            self.assertEqual(self.hub.config["trigger"],"hid:0231")

    def test_partial_grab_is_rolled_back(self):
        with patch("server.asyncio.get_running_loop"):
            i=server.Inputs(self.hub,server.DEFAULT_USB)
        i.nodes={"keyboard":(3,False),"mouse":(4,False)}
        i.pending={3:bytearray(),4:bytearray()}
        def ioctl(fd,request,value):
            if fd==4 and request==server.GRAB and value==1:raise OSError("busy")
        with patch.object(i,"complete",return_value=True),patch("server.fcntl.ioctl",side_effect=ioctl) as fn:
            self.assertFalse(i.grab(True))
            fn.assert_called_with(3,server.GRAB,0)

    def test_tls_interop(self):
        testbin=os.environ.get("LANSWITCH_TEST_BINARY")
        if not testbin:self.skipTest("build the Go test binary to include TLS interoperability")
        with patch.dict(os.environ,{"HOME":str(self.tmp)}):
            ctx,pin=server.tls_context()
        for reject in (False,True):
            with self.subTest(reject=reject):self.check_client(testbin,ctx,pin,reject)

    def check_client(self,binpath,ctx,pin,reject):
        incoming,outgoing=ssl.MemoryBIO(),ssl.MemoryBIO()
        tls=ctx.wrap_bio(incoming,outgoing,server_side=True)
        client_r,server_w=os.pipe();server_r,client_w=os.pipe()
        env=dict(os.environ,LANSWITCH_TEST_PIN="00"*32 if reject else pin,
            LANSWITCH_TEST_R=str(client_r),LANSWITCH_TEST_W=str(client_w),
            LANSWITCH_TEST_REJECT="1" if reject else "")
        proc=subprocess.Popen([binpath,"-test.run","^TestPipeTLS$"],pass_fds=(client_r,client_w),
            env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        os.close(client_r);os.close(client_w)
        def flush():
            while outgoing.pending:os.write(server_w,outgoing.read())
        def call(fn):
            while True:
                try:
                    val=fn();flush();return val
                except ssl.SSLWantReadError:
                    flush()
                    if not select.select([server_r],[],[],3)[0]:raise TimeoutError("test TLS")
                    packet=os.read(server_r,65536)
                    if not packet:raise EOFError("test TLS")
                    incoming.write(packet)
        try:
            if reject:
                with self.assertRaises((ssl.SSLError,EOFError,BrokenPipeError)):call(tls.do_handshake)
            else:
                call(tls.do_handshake)
                token,name,code=json.loads(call(lambda:tls.read(4096)))
                h=self.hub;h.code="31415926";h.expires=time.monotonic()+60
                status,ident=h.authenticate(token,name,code)
                self.assertEqual(status,"OK");tls.write(b"OK\n");flush()
                writer=Mock();writer.write.side_effect=lambda data:(tls.write(data),flush())
                writer.transport.get_write_buffer_size.return_value=0
                h.peers[ident]=writer;h.selected=ident;h.switch()
                with patch("server.asyncio.get_running_loop"):
                    i=server.Inputs(h,server.DEFAULT_USB)
                i.held[5]=set();i.pending[5]=bytearray()
                for event in [(2,0,7),(2,1,-3),(0,0,0),(1,30,1),(0,0,0)]:i.event(5,*event)
                h.local();tls.write(server.FRAME.pack(65535,2,0));flush()
                self.assertEqual(call(lambda:tls.read(1)),b"P")
            os.close(server_w);server_w=-1
            logs=proc.communicate(timeout=4)[0]
            self.assertEqual(proc.returncode,0,logs)
        finally:
            if server_w>=0:os.close(server_w)
            os.close(server_r)
            if proc.poll() is None:proc.kill();proc.wait()

if __name__=="__main__":
    unittest.main()
