import configparser
import json
import tempfile
import unittest
from pathlib import Path
from login_mode import prepare_profile

class ProfileTests(unittest.TestCase):
    def test_isolated_profile_follows_address_and_preserves_trust(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            old = home / "Deskflow" / "tls"
            old.mkdir(parents=True)
            (old / "trusted-clients").write_text("first")
            (old / "deskflow.pem").write_text("fixture")
            (home / "lanswitch").mkdir()
            (home / "lanswitch" / "settings.json").write_text(json.dumps({"trusted":{"one":"Laptop-1"}}))
            base = prepare_profile("192.168.1.10",home,"workstation") / "Deskflow"
            self.assertTrue((base/"tls"/"deskflow.pem").samefile(old/"deskflow.pem"))
            self.assertEqual((base/"tls"/"trusted-clients").read_text(),"first")
            (base/"tls"/"trusted-clients").write_text("new-trusted-client")
            prepare_profile("192.168.20.5",home,"workstation")
            self.assertEqual((old/"trusted-clients").read_text(),"first")
            self.assertEqual((base/"tls"/"trusted-clients").read_text(),"new-trusted-client")
            settings = configparser.ConfigParser()
            settings.read(base/"Deskflow.conf")
            self.assertEqual(settings["core"]["interface"],"192.168.20.5")
            self.assertEqual(settings["core"]["port"],"24821")
            self.assertTrue(settings.getboolean("security","checkPeerFingerprints"))
            self.assertIn("    Laptop-1\n",(base/"login-layout.conf").read_text())
            self.assertIn("right = windows-laptop",(base/"login-layout.conf").read_text())
