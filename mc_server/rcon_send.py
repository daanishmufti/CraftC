"""Send RCON commands to the local CraftC server: py rcon_send.py "whitelist off" "SLEEP 5" "time query day" """
import sys, time
from mcrcon import MCRcon
with MCRcon('localhost', 'craftc123', port=25575) as m:
    for c in sys.argv[1:]:
        if c.startswith('SLEEP '):
            time.sleep(float(c.split()[1])); continue
        print('>', c, '->', m.command(c))
