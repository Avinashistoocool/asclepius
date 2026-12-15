"""Vishnu launcher lifecycle: fresh run per launch, --resume, busy ports fail fast, restart backoff, tree kill."""
import argparse
import os
import socket
import subprocess
import sys
import time

import pytest
import zmq

from sanjeevani.common import bus, cli, proc
from sanjeevani.common import contract as C
from sanjeevani.vishnu import __main__ as vishnu


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("SANJEEVANI_DATA", str(tmp_path))
    return tmp_path


def test_each_launch_gets_a_fresh_run_dir(data):
    a = cli.launch_run_dir(None, resume=False)
    a.mkdir(parents=True)
    (a / "journal.jsonl").write_text('{"k":"x"}\n')
    cli.mark_latest(a)
    b = cli.launch_run_dir(None, resume=False)
    assert b != a and not (b / "journal.jsonl").exists()
    assert cli.launch_run_dir(None, resume=True) == a       # --resume continues the latest run
    assert cli.latest_run() == a                             # modules started on their own join it


def test_resume_without_previous_run_and_reused_run_dir_refuse(data):
    with pytest.raises(SystemExit, match="no previous run"):
        cli.launch_run_dir(None, resume=True)
    d = data / "mine"
    d.mkdir()
    assert cli.launch_run_dir(str(d), resume=False) == d    # empty dir is fine
    (d / "journal.jsonl").write_text("")
    with pytest.raises(SystemExit, match="--resume"):
        cli.launch_run_dir(str(d), resume=False)
    assert cli.launch_run_dir(str(d), resume=True) == d


def test_run_token_survives_resume(tmp_path):
    t = vishnu.run_token(tmp_path)
    assert vishnu.run_token(tmp_path) == t


def _listen():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen()
    return s, s.getsockname()[1]


def test_busy_bus_port_raises_port_in_use():
    s, port = _listen()
    try:
        with pytest.raises(bus.PortInUse):
            bus.bind_proxy(zmq.Context.instance(), f"tcp://127.0.0.1:{port}", f"tcp://127.0.0.1:{port + 1}")
    finally:
        s.close()


def test_preflight_names_the_pid_holding_a_port(tmp_path, monkeypatch):
    monkeypatch.setenv("SANJEEVANI_RUN_TOKEN", "t")
    s, port = _listen()
    try:
        args = argparse.Namespace(run_dir=str(tmp_path), web_port=port)
        sup = vishnu.Supervisor(args, ("sanjaya",))
        with pytest.raises(vishnu.StackError) as e:
            sup.preflight()
        assert f"port {port}" in e.value.text and f"PID {os.getpid()}" in e.value.text
        assert "python -m sanjeevani stop" in e.value.text
    finally:
        s.close()


def test_restart_backoff_and_give_up(tmp_path, monkeypatch):
    monkeypatch.setenv("SANJEEVANI_RUN_TOKEN", "t")
    sup = vishnu.Supervisor(argparse.Namespace(run_dir=str(tmp_path), web_port=0), ("brahma",))
    c = sup.children["brahma"]
    c.uptime = 1.0
    assert sup.restart_delay(c) == 0.0                       # first failure: at once
    c.restarts = 1
    delays = [sup.restart_delay(c) for _ in range(7)]
    assert delays[:3] == [1.0, 2.0, 4.0] and max(delays) == vishnu.BACKOFF_MAX_S
    assert c.fast_fails == 7
    c.uptime = vishnu.STABLE_S + 1                           # ran fine for a while: no backoff again
    assert sup.restart_delay(c) == 0.0 and c.fast_fails == 0


def test_no_restart_when_sitl_not_running(tmp_path, monkeypatch):
    monkeypatch.setenv("SANJEEVANI_RUN_TOKEN", "t")
    sup = vishnu.Supervisor(argparse.Namespace(run_dir=str(tmp_path), web_port=0), ("narada",))
    sent = []
    sup.pub = type("P", (), {"send": lambda self, *a, **k: sent.append(k)})()
    c = sup.children["narada"]
    c.popen = subprocess.Popen([sys.executable, "-c", f"raise SystemExit({C.EXIT_NO_SITL})"])
    c.popen.wait(10)
    sup.on_exit(c)
    assert sup.stop.is_set() and c.next_restart is None and c.restarts == 0
    assert "SITL not running" in sup.failed and sent[0]["level"] == "ERROR"


def test_is_stack_process():
    assert proc.is_stack_process(r"C:\v\python.exe -m sanjeevani --fleet x --sitl")
    assert proc.is_stack_process("python -m sanjeevani.vishnu.safety --fleet x")
    assert not proc.is_stack_process("python -m sanjeevani stop")
    assert not proc.is_stack_process("python scripts/sitl.py start")


def test_kill_tree_takes_grandchildren():
    code = ("import subprocess,sys,time;"
            "p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);"
            "print(p.pid,flush=True);time.sleep(60)")
    parent = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True,
                              **proc.popen_flags())
    grandchild = int(parent.stdout.readline())
    assert proc.alive(grandchild)
    proc.kill_tree(parent.pid)
    parent.wait(5)
    deadline = time.monotonic() + 5
    while proc.alive(grandchild) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not proc.alive(grandchild)


def test_config_error_stops_the_stack_with_the_reason(tmp_path, monkeypatch):
    monkeypatch.setenv("SANJEEVANI_RUN_TOKEN", "t")
    sup = vishnu.Supervisor(argparse.Namespace(run_dir=str(tmp_path), web_port=0), ("brahma",))
    sup.pub = type("P", (), {"send": lambda self, *a, **k: None})()
    c = sup.children["brahma"]
    c.log_path = str(tmp_path / "brahma.log")
    with open(c.log_path, "w") as fh:
        fh.write("noise\nCONFIG ERROR: fleet file x.yaml is invalid: radio r9 unknown\n")
    c.popen = subprocess.Popen([sys.executable, "-c", f"raise SystemExit({C.EXIT_CONFIG})"])
    c.popen.wait(10)
    sup.on_exit(c)
    assert sup.stop.is_set() and c.next_restart is None and c.restarts == 0
    assert "radio r9 unknown" in sup.failed and "/dev/cu." in sup.failed and "usb_serial" in sup.failed


def test_worker_with_bad_fleet_exits_78_instead_of_crash_looping(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("preset: x\ndrones: [{name: A}]\n")

    class W(bus.Worker):
        name = "w"

        def setup(self):
            from sanjeevani.common.config import load_fleet
            load_fleet(bad)

    with pytest.raises(SystemExit) as e:
        W().run()
    assert e.value.code == C.EXIT_CONFIG


def test_launcher_refuses_a_bad_fleet_before_starting_anything(tmp_path, data):
    bad = tmp_path / "bad.yaml"
    bad.write_text("preset: x\ndrones: [{name: A}]\n")
    assert vishnu.main(["--fleet", str(bad), "--run-dir", str(tmp_path / "run")]) == C.EXIT_CONFIG
    assert not (tmp_path / "run" / "logs").exists()


@pytest.mark.skipif(proc.IS_WIN, reason="POSIX orphan check")
def test_parent_gone_ignores_an_interpreter_shim(monkeypatch):
    monkeypatch.setenv(proc.SUPERVISOR_ENV, str(os.getpid()))   # supervisor alive, but not our direct parent
    monkeypatch.setattr(os, "getppid", lambda: 1)
    assert not proc.parent_gone()