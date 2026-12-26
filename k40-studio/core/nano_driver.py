"""Stock K40 M2 Nano (Lihuiyu CH341 USB) driver + safe SimulationDriver.

Hardware details:
  - USB bridge: QinHeng CH341A/B in parallel EPP mode (VID=0x1A86, PID=0x5512)
  - Windows driver required: WinUSB / libusb-win32 installed via Zadig
  - Endpoints: BULK OUT = 0x02, BULK IN = 0x82
  - Packet framing: 34-byte chunk: [0xA6, 0x00] + 30 payload bytes (padded with 'F'=0x46) + [0x00, CRC8]
  - Checksum: Dallas/Maxim 1-Wire CRC-8 (polynomial 0x8C) over payload bytes[2:32]
"""

from __future__ import annotations

import threading
import time
from typing import Callable, List, Optional, Tuple

from core.egv_encoder import EGVEncoder
from core.models import MachineConfig
from core.path_planner import PlannedJob

# CH341 USB identifiers & commands
M2_NANO_VID = 0x1A86
M2_NANO_PID = 0x5512
EP_OUT = 0x02
EP_IN = 0x82
CMD_STATUS = 0xA0
CMD_WRITE = 0xA6
PAD_BYTE = ord("F")  # 0x46

# M2 Nano status codes returned in response byte[1]
STATUS_OK = 206            # 0xCE - Ready / buffer accepted
STATUS_CRC_ERROR = 207     # 0xCF - Checksum mismatch, retransmit
STATUS_COMPLETE = 236      # 0xEC - Task finished
STATUS_BUSY = 238          # 0xEE - Buffer full, wait
STATUS_OVER = 239          # 0xEF - Limit / out-of-bounds


def _build_crc8_table() -> Tuple[int, ...]:
    table: List[int] = []
    for i in range(256):
        crc = i
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ 0x8C
            else:
                crc >>= 1
        table.append(crc)
    return tuple(table)


_CRC8_TABLE = _build_crc8_table()


def onewire_crc8(data: bytes) -> int:
    """Compute Dallas/Maxim 1-Wire CRC-8 (polynomial 0x8C)."""
    crc = 0
    for b in data:
        crc = _CRC8_TABLE[crc ^ b]
    return crc


def build_nano_packets(egv_data: bytes, chunk_size: int = 30) -> List[bytes]:
    """Slice an EGV byte stream into 34-byte CRC-protected CH341 packets."""
    if not egv_data:
        return []
    packets: List[bytes] = []
    for offset in range(0, len(egv_data), chunk_size):
        chunk = egv_data[offset : offset + chunk_size]
        if len(chunk) < chunk_size:
            chunk = chunk + bytes([PAD_BYTE]) * (chunk_size - len(chunk))
        crc = onewire_crc8(chunk)
        packet = bytes([CMD_WRITE, 0x00]) + chunk + bytes([0x00, crc])
        packets.append(packet)
    return packets


def list_connected_m2_nanos(vid: int = M2_NANO_VID, pid: int = M2_NANO_PID) -> List[str]:
    """List matching CH341 K40 USB devices visible via PyUSB."""
    try:
        import usb.core  # type: ignore

        devs = list(usb.core.find(find_all=True, idVendor=vid, idProduct=pid))
        results: List[str] = []
        for idx, dev in enumerate(devs):
            bus = getattr(dev, "bus", "?")
            addr = getattr(dev, "address", "?")
            results.append(f"M2 Nano #{idx} (USB {bus}:{addr} | {vid:04X}:{pid:04X})")
        return results
    except Exception:
        return []


class DriverError(RuntimeError):
    """Raised when the K40 USB hardware cannot be opened or communicates an error."""


class NanoLaserDriver:
    """High-level interface for both real M2 Nano USB hardware and Simulation mode."""

    def __init__(self, machine: MachineConfig):
        self.machine = machine
        self.encoder = EGVEncoder(machine)
        self._dev = None
        self._connected = False
        self._simulated = machine.simulate_mode
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()
        self._pause_event.set()  # set = running (not paused)
        self._lock = threading.Lock()
        self.head_x_mm: float = 0.0
        self.head_y_mm: float = 0.0
        self.last_status_text: str = "Disconnesso"
        self.last_packet_count: int = 0

    @property
    def is_connected(self) -> bool:
        return self._connected

    @property
    def is_simulated(self) -> bool:
        return self._simulated

    def update_machine(self, machine: MachineConfig) -> None:
        self.machine = machine
        self.encoder = EGVEncoder(machine)

    def connect(self, simulate: Optional[bool] = None) -> Tuple[bool, str]:
        if simulate is not None:
            self._simulated = simulate
        else:
            self._simulated = self.machine.simulate_mode

        if self._simulated:
            self._connected = True
            self.last_status_text = "Simulatore attivo (nessun laser fisico)"
            return True, self.last_status_text

        try:
            import usb.core  # type: ignore
            import usb.util  # type: ignore
        except ImportError as exc:
            self._connected = False
            msg = (
                "Libreria 'pyusb' non installata. Esegui: pip install pyusb libusb "
                "e su Windows installa il driver WinUSB tramite Zadig."
            )
            self.last_status_text = msg
            return False, f"{msg} ({exc})"

        try:
            devs = list(
                usb.core.find(
                    find_all=True,
                    idVendor=self.machine.usb_vid,
                    idProduct=self.machine.usb_pid,
                )
            )
            if not devs:
                self._connected = False
                msg = (
                    f"Scheda M2 Nano non trovata (USB {self.machine.usb_vid:04X}:{self.machine.usb_pid:04X}). "
                    "Verifica cavo USB, alimentazione e driver Zadig (WinUSB/libusb)."
                )
                self.last_status_text = msg
                return False, msg

            idx = min(self.machine.usb_index, len(devs) - 1)
            dev = devs[idx]
            try:
                if dev.is_kernel_driver_active(0):
                    dev.detach_kernel_driver(0)
            except Exception:
                pass
            dev.set_configuration()
            # CH341 parallel EPP initialization (mCH341_PARA_INIT = 0xB1)
            dev.ctrl_transfer(0x40, 0xB1, 0x0000, 0x0000, None, timeout=1000)

            self._dev = dev
            self._connected = True
            status = self.hello()
            self.last_status_text = f"Connesso a M2 Nano USB (stato={status})"
            return True, self.last_status_text
        except Exception as exc:
            self._connected = False
            self._dev = None
            msg = f"Errore connessione USB M2 Nano: {exc}"
            self.last_status_text = msg
            return False, msg

    def disconnect(self) -> None:
        self.stop()
        with self._lock:
            if self._dev is not None:
                try:
                    import usb.util  # type: ignore

                    usb.util.dispose_resources(self._dev)
                except Exception:
                    pass
                self._dev = None
            self._connected = False
            self.last_status_text = "Disconnesso"

    def pause(self) -> None:
        self._pause_event.clear()

    def resume(self) -> None:
        self._pause_event.set()

    @property
    def is_paused(self) -> bool:
        return not self._pause_event.is_set()

    def stop(self) -> None:
        self._stop_event.set()
        self._pause_event.set()

    def reset_run_flags(self) -> None:
        self._stop_event.clear()
        self._pause_event.set()

    def hello(self) -> int:
        if self._simulated or self._dev is None:
            return STATUS_OK
        with self._lock:
            self._dev.write(EP_OUT, bytes([CMD_STATUS]), timeout=1000)
            resp = bytes(self._dev.read(EP_IN, 6, timeout=1000))
            return int(resp[1]) if len(resp) >= 2 else STATUS_OK

    def _send_packet_with_retry(self, packet: bytes, retries: int = 5) -> None:
        if self._simulated or self._dev is None:
            return
        for attempt in range(retries):
            if self._stop_event.is_set():
                return
            self._pause_event.wait()
            with self._lock:
                self._dev.write(EP_OUT, packet, timeout=2000)
                # Poll status until controller accepts packet
                self._dev.write(EP_OUT, bytes([CMD_STATUS]), timeout=1000)
                resp = bytes(self._dev.read(EP_IN, 6, timeout=1000))
            code = int(resp[1]) if len(resp) >= 2 else STATUS_OK
            if code in (STATUS_OK, STATUS_COMPLETE):
                return
            if code == STATUS_BUSY:
                time.sleep(0.015)
                continue
            if code == STATUS_CRC_ERROR:
                time.sleep(0.005)
                continue
            if code == STATUS_OVER:
                raise DriverError("Finecorsa o limite area raggiunto (STATUS_OVER).")
        raise DriverError("Timeout comunicazione M2 Nano dopo tentativi multipli.")

    def send_egv(
        self,
        egv_data: bytes,
        progress_cb: Optional[Callable[[int, int], None]] = None,
    ) -> int:
        """Stream an EGV buffer as CRC-protected 34-byte packets. Returns packet count sent."""
        if not self._connected:
            raise DriverError("Dispositivo non connesso.")
        self.reset_run_flags()
        packets = build_nano_packets(egv_data)
        total = len(packets)
        self.last_packet_count = total
        for idx, pkt in enumerate(packets, start=1):
            if self._stop_event.is_set():
                break
            self._pause_event.wait()
            if self._simulated:
                time.sleep(min(0.002, 0.25 / max(1, total)))
            else:
                self._send_packet_with_retry(pkt)
            if progress_cb is not None:
                progress_cb(idx, total)
        return total

    def home(self) -> None:
        self.send_egv(self.encoder.encode_home())
        self.head_x_mm = 0.0
        self.head_y_mm = 0.0

    def unlock_rail(self) -> None:
        self.send_egv(self.encoder.encode_unlock_rail())

    def pulse(self, duration_ms: Optional[int] = None) -> None:
        ms = self.machine.pulse_duration_ms if duration_ms is None else duration_ms
        self.send_egv(self.encoder.encode_pulse(ms))

    def jog(self, dx_mm: float, dy_mm: float, speed_mm_s: Optional[float] = None) -> None:
        spd = self.machine.jog_speed_mm_s if speed_mm_s is None else speed_mm_s
        nx = max(0.0, min(self.machine.bed_width_mm, self.head_x_mm + dx_mm))
        ny = max(0.0, min(self.machine.bed_height_mm, self.head_y_mm + dy_mm))
        self.send_egv(self.encoder.encode_jog(nx - self.head_x_mm, ny - self.head_y_mm, spd))
        self.head_x_mm = nx
        self.head_y_mm = ny

    def frame(self, bounds: Tuple[float, float, float, float]) -> None:
        self.send_egv(self.encoder.encode_frame(bounds, self.machine.frame_speed_mm_s))

    def run_job(
        self,
        plan: PlannedJob,
        progress_cb: Optional[Callable[[int, int], None]] = None,
    ) -> bytes:
        egv = self.encoder.encode_job(plan)
        self.send_egv(egv, progress_cb=progress_cb)
        if self.machine.home_on_finish:
            self.head_x_mm = 0.0
            self.head_y_mm = 0.0
        return egv
