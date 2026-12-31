import asyncio
import signal

from config import load_config
from dashboard import DashboardServer
from local_ctrl_v2 import LocalCtrlV2Server
from remote_bridge import RemoteCloudBridge
from sc500_ws import SC500WebSocketManager
from storage import BridgeStorage


async def run_bridge():
    cfg = load_config()
    storage = BridgeStorage(cfg.db_path)
    storage.mark_all_devices_offline()
    sc500_mgr = SC500WebSocketManager(cfg, storage)
    local_ctrl = LocalCtrlV2Server(cfg, storage, sc500_mgr)
    remote_bridge = RemoteCloudBridge(cfg, storage, sc500_mgr)
    dashboard = DashboardServer(cfg, storage, sc500_mgr, remote_bridge)

    await sc500_mgr.start()
    await local_ctrl.start()
    dashboard.start()
    remote_bridge.start()

    stop_event = asyncio.Event()

    try:
        await stop_event.wait()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        await remote_bridge.stop()
        dashboard.stop()
        await local_ctrl.stop()
        await sc500_mgr.stop()
        storage.mark_all_devices_offline()
        storage.close()


if __name__ == "__main__":
    try:
        asyncio.run(run_bridge())
    except KeyboardInterrupt:
        print("\nYerel kopru kapatildi.")
