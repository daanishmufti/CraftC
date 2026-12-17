"""Send RCON commands to the local CraftC server:
python mc_server/rcon_send.py "whitelist off" "SLEEP 2" "time query day" """
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'minecraft'))
from rcon_client import RconClient  # noqa: E402

with RconClient('localhost', 'craftc123', port=25575) as m:
    for c in sys.argv[1:]:
        if c.startswith('SLEEP '):
            time.sleep(float(c.split()[1]))
            continue
        print('>', c, '->', m.command(c))
