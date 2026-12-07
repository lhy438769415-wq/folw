"""Windows desktop entry point. The workspace server listens on this PC only."""
import argparse
import ctypes
from http.server import ThreadingHTTPServer
import os
from pathlib import Path
import secrets
import sys
from threading import Thread
from time import sleep

import app


def data_directory():
    override=os.environ.get("WORKFLOW_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    executable=Path(sys.executable if getattr(sys,"frozen",False) else __file__).resolve()
    return executable.parent/"工作台数据"


def start(report=None):
    import msvcrt
    import webview

    directory=data_directory()
    directory.mkdir(parents=True,exist_ok=True)
    with (directory/"desktop.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError as error:
            raise RuntimeError("这份工作台已经打开。") from error
        app.configure_data(directory)
        app.setup()
        webview.settings["ALLOW_DOWNLOADS"]=True
        webview.settings["ALLOW_FILE_URLS"]=False
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"]=False
        with ThreadingHTTPServer(("127.0.0.1",0),app.Handler) as server:
            server.desktop_host=f"127.0.0.1:{server.server_port}"
            server.launch_key=secrets.token_urlsafe(32)
            address=f"http://{server.desktop_host}/desktop?key={server.launch_key}"
            Thread(target=server.serve_forever,daemon=True).start()
            try:
                window=webview.create_window("业务流程工作台",address,width=1120,height=820,
                                             min_size=(560,520),hidden=bool(report))
                if report:
                    def verify():
                        try:
                            for _ in range(30):
                                if window.evaluate_js("Boolean(document.getElementById('intake') || document.getElementById('flow-select'))"):
                                    report.write_text("desktop ready\n",encoding="utf-8")
                                    break
                                sleep(.2)
                            else:
                                report.write_text("desktop page not ready\n",encoding="utf-8")
                        finally:
                            window.destroy()
                    window.events.loaded+=verify
                webview.start(gui="edgechromium",storage_path=str(directory/"webview"))
            finally:
                server.shutdown()


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("--smoke-report",type=Path,help=argparse.SUPPRESS)
    args=cli.parse_args()
    try:
        start(args.smoke_report)
    except Exception as error:
        if args.smoke_report:
            args.smoke_report.write_text(str(error),encoding="utf-8")
            sys.exit(1)
        ctypes.windll.user32.MessageBoxW(None,str(error),"业务流程工作台",0x10)
