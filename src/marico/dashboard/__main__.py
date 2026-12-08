import sys
from marico.dashboard.build import build_dashboard

print(build_dashboard(sys.argv[1] if len(sys.argv) > 1 else "out/sim"))
