#!/usr/bin/env python3
"""Exercise only an inert local stand-in, never the real third-party application."""
import tempfile,subprocess
from pathlib import Path
root=Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix="anberhub-local-hub-") as tmp:
    tmp=Path(tmp);missing=tmp/"missing/anberhub";missing.mkdir(parents=True)
    ports=tmp/"test ports";app=ports/"anberhub";app.mkdir(parents=True)
    other=ports/"oldbits-hub";other.mkdir()
    (other/"lbhub").write_bytes(b"fixture")
    script=ports/"OldBits Hub.sh"
    script.write_text('#!/bin/bash\nset -eu\n[ "$#" -eq 0 ]\nprintf ok > "$(dirname "$0")/returned"\n')
    exe=root/"build/host/anberhub_local_hub_test"
    subprocess.run(["c++","-std=c++17",str(root/"tests/local_hub_test.cpp"),"-o",str(exe)],check=True)
    subprocess.run([str(exe),str(missing/"catalog.tsv"),str(app/"catalog.tsv")],check=True)
    assert (ports/"returned").read_text()=="ok"
