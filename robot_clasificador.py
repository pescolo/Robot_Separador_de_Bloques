import asyncio
import threading
from queue import Queue
import tkinter as tk
from tkinter import ttk
import tempfile
import os
from pybricksdev.ble import find_device
from pybricksdev.connections.pybricks import PybricksHubBLE

def create_program(drive_cmd: str, claw_cmd: str) -> str:
    drive_commands = {
        'izquierda': "motorC.run(-300)",
        'derecha': "motorC.run(300)",
        'empujar': "motorF.run(500)",
        'tirar': "motorF.run(-500)"
    }

    drive_code = drive_commands.get(drive_cmd, "motorC.stop(); motorF.stop()")

    program = f"""
from pybricks.hubs import PrimeHub
from pybricks.pupdevices import Motor
from pybricks.parameters import Port
from pybricks.tools import wait

hub = PrimeHub()

motorC = Motor(Port.C)
motorF = Motor(Port.F)

{drive_code}

wait(300)
motorC.stop()
motorF.stop()
"""
    return program


async def execute_command(hub, drive_cmd, claw_cmd, logger):
    program = create_program(drive_cmd, claw_cmd)

    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".py") as temp_file:
            temp_file.write(program.encode("utf-8"))
            temp_file_path = temp_file.name

        logger(f"Enviando programa al hub desde archivo temporal: {temp_file_path}")

        await hub.run(temp_file_path)
        logger(f"Comando ejecutado: drive={drive_cmd}, claw={claw_cmd}")

    except Exception as e:
        logger(f"ERROR ejecutando el comando: {e}")
    finally:
        if 'temp_file_path' in locals() and os.path.exists(temp_file_path):
            os.remove(temp_file_path)


class BLEWorker:
    def __init__(self, log_queue: Queue):
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self._thread_main, daemon=True)
        self.queue = None
        self.hub = None
        self.running = threading.Event()
        self.log_queue = log_queue
        self.avanzar_activo = False

    def log(self, msg: str):
        self.log_queue.put(msg)

    def _thread_main(self):
        asyncio.set_event_loop(self.loop)
        self.queue = asyncio.Queue()
        self.loop.create_task(self._runner())
        self.loop.run_forever()

    async def _runner(self):
        try:
            self.log("Buscando hub Bluetooth…")
            device = await find_device()
            if not device:
                self.log("No se encontró hub.")
                return

            self.hub = PybricksHubBLE(device)
            await self.hub.connect()
            self.log("Conectado al hub. Listo para mover.")
            self.running.set()

            while True:
                drive_cmd = await self.queue.get()
                await execute_command(self.hub, drive_cmd, self.avanzar_activo, self.log)

        except asyncio.CancelledError:
            pass
        except Exception as e:
            self.log(f"Error en worker: {e}")
        finally:
            if self.hub:
                try:
                    await self.hub.disconnect()
                    self.log("Hub desconectado.")
                except Exception as e:
                    self.log(f"Error al desconectar: {e}")
            self.running.clear()

    def start(self):
        if not self.thread.is_alive():
            self.thread.start()

    def stop(self):
        if self.loop.is_running():
            for task in asyncio.all_tasks(self.loop):
                task.cancel()
            self.loop.call_soon_threadsafe(self.loop.stop)

    def send_command(self, cmd: str):
        if self.loop.is_running() and self.queue is not None:
            self.loop.call_soon_threadsafe(self.queue.put_nowait, cmd)


def main_gui():
    root = tk.Tk()
    root.title("Control del Robot Separador de Bloques")
    root.geometry("420x520")

    log_queue = Queue()
    worker = BLEWorker(log_queue)
    worker.start()

    frame_log = ttk.LabelFrame(root, text="Estado")
    frame_log.pack(fill="both", padx=10, pady=10)

    txt = tk.Text(frame_log, height=10, state="disabled")
    txt.pack(fill="both", padx=5, pady=5)

    def update_logs():
        while not log_queue.empty():
            msg = log_queue.get()
            txt.config(state="normal")
            txt.insert("end", msg + "\n")
            txt.see("end")
            txt.config(state="disabled")
        root.after(100, update_logs)

    update_logs()

    frame_move = ttk.LabelFrame(root, text="Movimiento (A y C)")
    frame_move.pack(fill="both", padx=10, pady=10)

    ttk.Button(frame_move, text="⬅ Izquierda", command=lambda: worker.send_command("izquierda")).grid(row=1, column=0, pady=5)
    ttk.Button(frame_move, text="➡ Derecha", command=lambda: worker.send_command("derecha")).grid(row=1, column=2, pady=5)
    ttk.Button(frame_move, text="Empujar bloque", command=lambda: worker.send_command("empujar")).grid(row=2, column=1, pady=5)
    ttk.Button(frame_move, text="Tirar bloque", command=lambda: worker.send_command("tirar")).grid(row=3, column=1, pady=5)

    frame_conn = ttk.LabelFrame(root, text="Conexión")
    frame_conn.pack(fill="both", padx=10, pady=10)

    btn_connect = ttk.Button(frame_conn, text="Conectar", command=lambda: connect_worker(worker, btn_connect, btn_disconnect))
    btn_connect.grid(row=0, column=0, padx=5, pady=5)

    btn_disconnect = ttk.Button(frame_conn, text="Desconectar", state="disabled", command=lambda: disconnect_worker(worker, btn_connect, btn_disconnect))
    btn_disconnect.grid(row=0, column=1, padx=5, pady=5)

    def connect_worker(worker, btn_connect, btn_disconnect):
        if not worker.running.is_set():
            worker.start()
            btn_connect.config(state="disabled")
            btn_disconnect.config(state="normal")
            worker.log("Conectando al dispositivo...")

    def disconnect_worker(worker, btn_connect, btn_disconnect):
        worker.stop()
        btn_connect.config(state="normal")
        btn_disconnect.config(state="disabled")
        worker.log("Desconectado del dispositivo...")

    def on_close():
        worker.stop()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)

    root.mainloop()


if __name__ == "__main__":
    main_gui()
