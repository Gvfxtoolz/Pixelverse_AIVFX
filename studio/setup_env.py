"""Create the tools environment. Run with Python 3.11:  python setup_env.py <env_dir> <pip packages...>
Standard library only. Prints progress so the app can show it."""
import subprocess
import sys
import venv

env, pk = sys.argv[1], sys.argv[2:]
print(f"creating {env} ...", flush=True)
venv.EnvBuilder(with_pip=True, clear=False).create(env)
py = env + ("/Scripts/python.exe" if sys.platform == "win32" else "/bin/python")
for cmd in ([py, "-m", "pip", "install", "--upgrade", "pip"], [py, "-m", "pip", "install"] + pk):
    print("$", " ".join(cmd), flush=True)
    if subprocess.call(cmd):
        sys.exit("pip failed (see the log above)")
print("done", flush=True)
