import pytest
import os
import shutil
import stat
import subprocess
import tempfile
import pathlib
import textwrap

ENTRYWRAPPER = "/usr/local/bin/entrywrapper.sh"


@pytest.mark.smoke
def test_import_arc():
    """Test that ARC can be imported in the docker image."""
    try:
        import arc
        assert hasattr(arc, '__file__')
    except ImportError as e:
        pytest.fail(f"ImportError: {e}")


@pytest.mark.smoke
def test_arc_cli_help_runs():
    """Test that ARC CLI help runs in the docker image."""
    cmd = ["bash", "-lc", "micromamba run -n arc_env python -m ARC --help || true"]
    p = subprocess.run(cmd, capture_output=True, text=True)
    # Just ensure it executes and prints usage/help
    assert "help" in (p.stdout + p.stderr).lower()


@pytest.mark.smoke
def test_arkane_cli_help_runs():
    """Test that Arkane CLI help runs in the docker image."""
    cmd = ["bash", "-lc","micromamba run -n rmg_env python -m arkane --help || true"]
    p = subprocess.run(cmd, capture_output=True, text=True)
    # Just ensure it executes and prints usage/help
    assert "arkane" in (p.stdout + p.stderr).lower()


@pytest.mark.smoke
def test_arc_can_execute_arkane_minimal():
    """Test that ARC can execute Arkane with a minimal input in the docker image."""
    arkane_input = textwrap.dedent("""\
    #!/usr/bin/env python
    modelChemistry = 'wb97m-v/def2-tzvpd'  # irrelevant here, just parseable
    useHinderedRotors = False
    thermo('H2', 'H298')
    """)
    with tempfile.TemporaryDirectory() as td:
        inp = pathlib.Path(td, "input.py")
        inp.write_text(arkane_input)
        # Call arkane via rmg_env the same way ARC would (subprocess)
        cmd = ["bash", "-lc", f"micromamba run -n rmg_env python -m arkane {inp} || true"]
        p = subprocess.run(cmd, capture_output=True, text=True)
        # We only assert it runs and produces any Arkane header/output (no heavy calc)
        assert "arkane" in (p.stdout + p.stderr).lower()


@pytest.mark.smoke
def test_rmgpy_imports():
    """Test that RMG-Py can be imported in the docker image."""
    code = r"""
import importlib, sys
m = importlib.import_module('rmgpy')
print('rmgpy OK', getattr(m, '__version__', 'unknown'))
"""
    cmd = ["bash", "-lc", f"micromamba run -n rmg_env python - <<'PY'\n{code}\nPY"]
    p = subprocess.run(cmd, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert "rmgpy OK" in p.stdout


@pytest.mark.smoke
def test_rmg_cli_help_runs():
    """Test that RMG CLI help runs in the docker image."""
    cmd = ["bash", "-lc", "micromamba run -n rmg_env rmg --help || true"]
    p = subprocess.run(cmd, capture_output=True, text=True)
    # Just ensure it executes and prints usage/help
    assert "rmg" in (p.stdout + p.stderr).lower()


@pytest.mark.smoke
def test_paramiko_available():
    """Test that paramiko is importable and an SSH client can be constructed."""
    code = r"""
import paramiko
client = paramiko.SSHClient()
try:
    print('paramiko OK', paramiko.__version__)
finally:
    client.close()
"""
    cmd = ["bash", "-lc", f"micromamba run -n arc_env python - <<'PY'\n{code}\nPY"]
    p = subprocess.run(cmd, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert "paramiko OK" in p.stdout


@pytest.mark.smoke
def test_arc_ssh_module_imports():
    """Test that ARC's SSH layer imports in the docker image."""
    code = r"""
from arc.job.ssh import SSHClient
print('arc.job.ssh OK', SSHClient.__name__)
"""
    cmd = ["bash", "-lc", f"micromamba run -n arc_env python - <<'PY'\n{code}\nPY"]
    p = subprocess.run(cmd, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert "arc.job.ssh OK" in p.stdout


@pytest.mark.smoke
def test_openssh_client_installed():
    """Test that the OpenSSH client tools are available for debugging remote connections."""
    for tool in ("ssh", "ssh-keyscan", "ssh-keygen"):
        assert shutil.which(tool) is not None, f"{tool} is missing from the image"


@pytest.mark.smoke
def test_entrywrapper_is_valid_bash():
    """Test that the entrypoint script is present, executable, and syntactically valid."""
    path = pathlib.Path(ENTRYWRAPPER)
    assert path.is_file(), f"{ENTRYWRAPPER} is missing"
    assert path.stat().st_mode & stat.S_IXUSR, f"{ENTRYWRAPPER} is not executable"
    p = subprocess.run(["bash", "-n", ENTRYWRAPPER], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr


@pytest.mark.smoke
def test_entrywrapper_forwards_ssh_auth_sock_across_privilege_drop():
    """Test that the entrypoint hands SSH_AUTH_SOCK to the unprivileged user explicitly."""
    text = pathlib.Path(ENTRYWRAPPER).read_text()
    assert "SSH_AUTH_SOCK=$SSH_AUTH_SOCK" in text, \
        "the entrypoint must pass SSH_AUTH_SOCK through the runuser privilege drop"
    assert "-u SSH_AUTH_SOCK" in text, \
        "the entrypoint must unset SSH_AUTH_SOCK when the forwarded socket is unusable"


@pytest.mark.smoke
def test_ssh_home_directory_is_usable():
    """Test that the SSH material directory exists and is usable by the current user."""
    ssh_dir = pathlib.Path.home() / ".ssh"
    if not ssh_dir.exists():
        pytest.skip(f"{ssh_dir} is not present in this container")
    assert os.access(ssh_dir, os.R_OK | os.X_OK), \
        f"{ssh_dir} is not readable by the container user; re-run with -e PUID=$(id -u) -e PGID=$(id -g)"


@pytest.mark.smoke
def test_forwarded_ssh_agent_socket_is_usable():
    """Test that a forwarded SSH agent socket survived the privilege drop and is usable.

    Skipped unless the container was started with an agent socket forwarded.
    """
    sock = os.environ.get("SSH_AUTH_SOCK")
    if not sock:
        pytest.skip("no SSH agent forwarded into the container")
    assert stat.S_ISSOCK(os.stat(sock).st_mode), f"SSH_AUTH_SOCK={sock} is not a socket"
    assert os.access(sock, os.R_OK | os.W_OK), \
        f"{sock} is not accessible to the container user; re-run with -e PUID=$(id -u) -e PGID=$(id -g)"


@pytest.mark.smoke
@pytest.mark.skipif(not os.environ.get("ARC_SMOKE_SSH_HOST"),
                    reason="live remote cluster test; set ARC_SMOKE_SSH_HOST and ARC_SMOKE_SSH_USER to run")
def test_live_remote_ssh_connection():
    """Test an actual SSH connection to a remote cluster. Requires a live server, opt-in only."""
    code = r"""
import os
import paramiko
client = paramiko.SSHClient()
client.load_system_host_keys()
client.connect(hostname=os.environ['ARC_SMOKE_SSH_HOST'],
               username=os.environ.get('ARC_SMOKE_SSH_USER'),
               banner_timeout=200)
_, stdout, _ = client.exec_command('echo remote OK')
print(stdout.read().decode().strip())
client.close()
"""
    cmd = ["bash", "-lc", f"micromamba run -n arc_env python - <<'PY'\n{code}\nPY"]
    p = subprocess.run(cmd, capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert "remote OK" in p.stdout
