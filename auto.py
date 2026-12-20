import json
import os
import queue
import subprocess
import tkinter as tk
from tkinter import ttk, messagebox
from tkinter.scrolledtext import ScrolledText
from tkcalendar import Calendar
from babel.dates import format_datetime
import uiautomator2 as u2
from datetime import datetime, time, date, timedelta
import time as time_module
from threading import Thread, Event

# ------------------------------------------------------------------ cấu hình
ADB_PATH = 'adb'   # nếu adb không nằm trong PATH, trỏ tới adb.exe của LDPlayer,
                   # ví dụ r'C:\LDPlayer\LDPlayer9\adb.exe'
LAST_ADB_OUTPUT = ''   # kết quả thô của lần `adb devices` gần nhất, dùng để chẩn đoán
CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'config.json')
DEFAULT_SERIALS = {'LD1': 'emulator-5554', 'LD2': 'emulator-5556'}


def load_config():
    try:
        with open(CONFIG_FILE, encoding='utf-8') as f:
            data = json.load(f)
        return {k: data.get(k, v) for k, v in DEFAULT_SERIALS.items()}
    except (OSError, ValueError):
        return dict(DEFAULT_SERIALS)


def save_config(serials):
    try:
        with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
            json.dump(serials, f, indent=2)
    except OSError:
        pass


def list_adb_devices(timeout=8):
    """Trả về danh sách serial đang online từ `adb devices`."""
    flags = 0x08000000 if os.name == 'nt' else 0   # ẩn cửa sổ console trên Windows
    global LAST_ADB_OUTPUT
    proc = subprocess.run([ADB_PATH, 'devices'], capture_output=True, text=True,
                          timeout=timeout, creationflags=flags)
    out = proc.stdout
    LAST_ADB_OUTPUT = (proc.stdout + proc.stderr).strip()
    found = []
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[1] == 'device':
            found.append(parts[0])
    return found
TARGET_TIME = time(5, 59, 45)
NGAY_LUI = 2   # đặt trước 2 ngày: sân ngày 1/11 mở đặt từ 30/10

# --- tinh chỉnh tốc độ ---
DUNG_XPATH = True         # True = xpath (cách cũ); False = selector UiSelector (thử nghiệm, có thể chậm hơn tùy app)
CLICK_TIMEOUT = 3         # chờ tối đa (giây) cho mỗi nút xuất hiện rồi bấm ngay
LOAD_TIMEOUT = 0.4        # chờ màn hình đặt sân load trước khi bấm 'Đóng' và thử lại
CHI_BAM_KHI_SAN_SANG = True  # chỉ bấm khi nút đã enabled (tránh bấm lúc nút chưa sẵn sàng)
CHO_SAN_SANG = 2.0        # chờ tối đa (giây) cho nút enabled; quá thời gian thì vẫn bấm như cũ
# Nghỉ thêm (giây) SAU khi bấm từng bước, để app kịp chuyển màn hình. Mặc định 0.
# Ví dụ nếu bước giờ hay bị hụt: {'giờ': 0.1, 'tiếp tục 1': 0.1}
# Tên bước: chọn năm, tháng, ngày, giờ, tiếp tục 1, chọn sân, tiếp tục 2, điều khoản, xác nhận
DO_TRE_BUOC = {}

TIMES = (
    '06:00 - 07:00', '07:00 - 08:00', '08:00 - 09:00',
    '09:00 - 10:00', '10:00 - 11:00', '11:00 - 12:00',
    '14:00 - 15:00', '15:00 - 16:00', '16:00 - 17:00',
    '17:00 - 18:00', '18:00 - 19:00', '19:00 - 20:00',
    '20:00 - 21:00',
)

# bảng màu
C_BG = '#f3f4f6'
C_CARD = '#ffffff'
C_HEADER = '#1e293b'
C_PRIMARY = '#2563eb'
C_PRIMARY_DK = '#1d4ed8'
C_SECOND = '#0f766e'
C_SECOND_DK = '#115e59'
C_DANGER = '#dc2626'
C_DANGER_DK = '#b91c1c'
C_TEXT = '#111827'
C_MUTED = '#6b7280'
C_BORDER = '#e5e7eb'

FONT = ('Segoe UI', 10)
FONT_B = ('Segoe UI Semibold', 10)
FONT_H = ('Segoe UI Semibold', 11)
FONT_T = ('Segoe UI Semibold', 18)
FONT_LOG = ('Consolas', 9)

# hàng đợi để các thread phụ cập nhật giao diện an toàn
ui_queue = queue.Queue()
stop_event = Event()
running = 0


def ui(fn, *args):
    """Đưa một lệnh vào hàng đợi, luồng chính sẽ thực thi."""
    ui_queue.put((fn, args))


def log(msg, level='info'):
    ui(_append_log, msg, level)


def _append_log(msg, level):
    stamp = datetime.now().strftime('%H:%M:%S')
    log_box.configure(state='normal')
    log_box.insert('end', f'[{stamp}] ', 'time')
    log_box.insert('end', msg + '\n', level)
    log_box.see('end')
    log_box.configure(state='disabled')


def poll_queue():
    while True:
        try:
            fn, args = ui_queue.get_nowait()
        except queue.Empty:
            break
        fn(*args)
    window.after(100, poll_queue)


# ------------------------------------------------------------------ hàm đặt sân
def bay_gio():
    """Giờ hiện tại dạng HH:MM:SS.mmm để đối chiếu với giờ mở đặt."""
    return datetime.now().strftime('%H:%M:%S.%f')[:-3]


def can_chon_thang(dt):
    """True nếu ngày đặt nằm sang tháng sau so với ngày mở đặt (lùi NGAY_LUI ngày).
    Ví dụ NGAY_LUI=2: 1/11 -> mở đặt 30/10 (khác tháng) ; 2/11 -> 31/10 (khác tháng);
    3/11 -> 1/11 (cùng tháng)."""
    return (dt - timedelta(days=NGAY_LUI)).month != dt.month


def _sel(device, desc=None, rid=None):
    return device(description=desc) if desc is not None else device(resourceId=rid)


def _sel_ready(device, desc=None, rid=None):
    if desc is not None:
        return device(description=desc, enabled=True)
    return device(resourceId=rid, enabled=True)


def bam(device, desc=None, rid=None, timeout=CLICK_TIMEOUT):
    """Chờ phần tử xuất hiện (và sẵn sàng) rồi bấm ngay, theo content-desc hoặc resource-id."""
    if DUNG_XPATH:
        cond = f'@content-desc="{desc}"' if desc is not None else f'@resource-id="{rid}"'
        if CHI_BAM_KHI_SAN_SANG:
            el = device.xpath(f'//*[{cond} and @enabled="true"]').wait(timeout=CHO_SAN_SANG)
            if el:
                if hasattr(el, 'click'):
                    el.click()          # bấm đúng phần tử vừa tìm được, không dump lại
                else:
                    device.xpath(f'//*[{cond} and @enabled="true"]').click()
                return
        device.xpath(f'//*[{cond}]').click()    # dự phòng: bấm như cách cũ
    else:
        if CHI_BAM_KHI_SAN_SANG and _sel_ready(device, desc, rid).click_exists(timeout=CHO_SAN_SANG):
            return
        _sel(device, desc, rid).click(timeout=timeout)


def co_mat(device, desc, timeout):
    if DUNG_XPATH:
        return device.xpath(f'//*[@content-desc="{desc}"]').wait(timeout=timeout)
    return device(description=desc).exists(timeout=timeout)


def bam_neu_co(device, desc, timeout=0.5):
    """Bấm nếu có, không có thì bỏ qua (không ném lỗi)."""
    if DUNG_XPATH:
        el = device.xpath(f'//*[@content-desc="{desc}"]')
        if el.wait(timeout=timeout):
            el.click()
    else:
        device(description=desc).click_exists(timeout=timeout)


def dat_san(device, gio, dt, loai, ten='', xac_nhan=True):
    """
    device : đối tượng u2
    gio    : khung giờ, ví dụ '06:00 - 07:00'
    dt     : ngày (datetime.date)
    loai   : 's501' hoặc 'masteri'
    ten    : tên hiển thị (LD1, LD2)
    xac_nhan : False = chạy thử, dừng trước bước bấm 'Xác nhận'
    """
    mo = format_datetime(dt, "'Tháng' M", locale='vi')
    ngay = format_datetime(dt, "d, EEEE, d 'tháng' M, yyyy", locale='vi')
    la_s501 = (loai == 's501')          # chỉ dùng để chọn sân S5
    sang_thang = can_chon_thang(dt)     # chỉ khi sang tháng mới phải bấm 'Chọn năm'
    dau_hieu = 'Chọn năm' if sang_thang else ngay   # dấu hiệu màn hình đã load xong

    log(f'{ten}: chờ đến {TARGET_TIME.strftime("%H:%M:%S")}...')
    while datetime.now().time() < TARGET_TIME:
        if stop_event.is_set():
            log(f'{ten}: đã dừng', 'warn')
            return
        time_module.sleep(0.05)

    so_lan_tai_lai = 0
    while not stop_event.is_set():
        bam(device, 'Sân bóng đá')

        # co_mat đã tự chờ tối đa LOAD_TIMEOUT nên không cần sleep cố định
        if not co_mat(device, dau_hieu, LOAD_TIMEOUT):
            so_lan_tai_lai += 1
            log(f'{ten}: tải lại màn hình (lần {so_lan_tai_lai})...', 'warn')
            bam_neu_co(device, 'Đóng')
            continue

        log(f'{ten}: màn hình tải được lúc {bay_gio()} sau {so_lan_tai_lai} lần tải lại')
        log(f'{ten}: bắt đầu đặt ({loai}, {gio})' + (' - ngày sang tháng' if sang_thang else ''))
        t0 = start = time_module.time()
        chi_tiet = []

        def ghi(ten_buoc):
            nonlocal t0
            nghi = DO_TRE_BUOC.get(ten_buoc, 0)
            if nghi:
                time_module.sleep(nghi)
            now = time_module.time()
            chi_tiet.append(f'{ten_buoc} {now - t0:.2f}s')
            t0 = now

        if sang_thang:
            bam(device, 'Chọn năm');  ghi('chọn năm')
            bam(device, mo);          ghi('tháng')

        bam(device, ngay);            ghi('ngày')
        bam(device, gio);             ghi('giờ')
        bam(device, 'Tiếp tục');      ghi('tiếp tục 1')

        if la_s501:
            bam(device, 'S5 - Sân bóng đá 7');  ghi('chọn sân')

        bam(device, 'Tiếp tục');                ghi('tiếp tục 2')
        bam(device, ', bao gồm cả hạn mức và phí theo quy định');  ghi('điều khoản')

        if xac_nhan:
            bam(device, 'Xác nhận');                ghi('xác nhận')    # hoàn tất đặt sân
        else:
            log(f'{ten}: chế độ thử - dừng trước bước xác nhận, CHƯA đặt thật', 'warn')

        elapsed = time_module.time() - start
        if xac_nhan:
            log(f'{ten}: hoàn tất lúc {bay_gio()} (mất {elapsed:.2f} giây)', 'ok')
        else:
            log(f'{ten}: chạy thử xong lúc {bay_gio()} (mất {elapsed:.2f} giây), chưa đặt thật', 'ok')
        log(f'{ten}: chi tiết - ' + ' | '.join(chi_tiet))
        return

    log(f'{ten}: đã dừng', 'warn')


def worker(serial, gio, dt, loai, ten, xac_nhan=True):
    try:
        log(f'{ten}: kết nối {serial}...')
        device = u2.connect(serial)
        dat_san(device, gio, dt, loai, ten, xac_nhan)
    except Exception as e:  # noqa: BLE001
        log(f'{ten}: lỗi - {e}', 'err')
    finally:
        ui(on_worker_done)


# ------------------------------------------------------------------ điều khiển
def set_running(state, thu=False):
    for b in (btn_s501, btn_masteri):
        b.configure(state='disabled' if state else 'normal')
    btn_stop.configure(state='normal' if state else 'disabled')
    combo1.configure(state='disabled' if state else 'readonly')
    combo2.configure(state='disabled' if state else 'readonly')
    serial1.configure(state='disabled' if state else 'normal')
    serial2.configure(state='disabled' if state else 'normal')
    btn_scan.configure(state='disabled' if state else 'normal')
    chk_thu.configure(state='disabled' if state else 'normal')
    status_var.set(('Đang chạy thử...' if thu else 'Đang chạy...') if state else 'Sẵn sàng')
    status_dot.configure(fg=C_PRIMARY if state else '#16a34a')


def on_worker_done():
    global running
    running -= 1
    if running <= 0:
        running = 0
        set_running(False)


def chay(loai):
    global running
    gio1, gio2 = combo1.get(), combo2.get()
    if not gio1 or not gio2:
        messagebox.showwarning('Thiếu thông tin', 'Hãy chọn giờ cho cả LD1 và LD2.')
        return
    s1, s2 = serial1.get().strip(), serial2.get().strip()
    if not s1 or not s2:
        messagebox.showwarning('Thiếu thông tin', 'Hãy nhập serial cho cả LD1 và LD2.')
        return
    if s1 == s2:
        messagebox.showwarning('Trùng thiết bị', 'LD1 và LD2 đang dùng cùng một serial.')
        return
    save_config({'LD1': s1, 'LD2': s2})
    dt = cal.selection_get()
    if dt < date.today():
        messagebox.showwarning('Ngày không hợp lệ', 'Không thể đặt sân cho ngày đã qua.')
        return

    stop_event.clear()
    ten_loai = 'S501' if loai == 's501' else 'Masteri'
    thu = che_do_thu.get()
    tieu_de = 'CHẠY THỬ' if thu else 'Đặt sân'
    log(f'--- {tieu_de} {ten_loai} ngày {dt.strftime("%d/%m/%Y")} ---', 'head')
    running = 2
    set_running(True, thu)
    for ten, serial, gio in (('LD1', s1, gio1), ('LD2', s2, gio2)):
        Thread(target=worker, args=(serial, gio, dt, loai, ten, not thu), daemon=True).start()


def dung():
    stop_event.set()
    log('Đã gửi lệnh dừng...', 'warn')


def clear_log():
    log_box.configure(state='normal')
    log_box.delete('1.0', 'end')
    log_box.configure(state='disabled')


def quet_thiet_bi(tu_dien=True):
    if str(btn_scan['state']) == 'disabled':    # đang quét rồi
        return
    btn_scan.configure(state='disabled')
    log('Đang quét thiết bị qua adb...')

    def job():
        try:
            found = list_adb_devices()
        except FileNotFoundError:
            log('Không tìm thấy adb. Hãy sửa ADB_PATH ở đầu file.', 'err')
            found = None
        except Exception as e:  # noqa: BLE001
            log(f'Lỗi khi quét: {e}', 'err')
            found = None
        ui(_apply_scan, found, tu_dien)

    Thread(target=job, daemon=True).start()


def _apply_scan(found, tu_dien=True):
    btn_scan.configure(state='normal')
    if found is None:
        return
    if len(found) < 2:
        # hiện nguyên văn kết quả adb, kể cả thiết bị offline/unauthorized đang bị lọc bỏ
        log('adb devices trả về: ' + LAST_ADB_OUTPUT.replace('\n', ' | '), 'warn')
    if not found:
        log('Không có thiết bị nào đang online. Hãy bật giả lập và bật ADB.', 'warn')
        return
    log('Thiết bị tìm thấy: ' + ', '.join(found), 'ok')
    serial1['values'] = found
    serial2['values'] = found
    if tu_dien:
        # tự điền nếu serial hiện tại không còn tồn tại
        if serial1.get() not in found:
            serial1.set(found[0])
        if serial2.get() not in found or serial2.get() == serial1.get():
            others = [d for d in found if d != serial1.get()]
            serial2.set(others[0] if others else '')


def cap_nhat_nut():
    thu = che_do_thu.get()
    btn_s501.configure(text='Chạy thử S501' if thu else 'Đặt sân S501')
    btn_masteri.configure(text='Chạy thử Masteri' if thu else 'Đặt sân Masteri')


def lam_moi_danh_sach():
    """Chạy ngay trước khi dropdown serial mở ra: cập nhật danh sách thiết bị (nhanh, timeout 2 giây)."""
    try:
        found = list_adb_devices(timeout=2)
    except Exception:  # noqa: BLE001
        return
    if found:
        serial1['values'] = found
        serial2['values'] = found


def tick_clock():
    clock_var.set(datetime.now().strftime('%H:%M:%S'))
    window.after(1000, tick_clock)


def update_combo2(_=None):
    combo2['values'] = [t for t in TIMES if t != combo1.get()]


def update_combo1(_=None):
    combo1['values'] = [t for t in TIMES if t != combo2.get()]


# ------------------------------------------------------------------ giao diện
window = tk.Tk()
window.title('Vinhomes Đặt Sân')
window.geometry('560x880')
window.minsize(520, 840)
window.configure(bg=C_BG)

style = ttk.Style()
style.theme_use('clam')
style.configure('.', font=FONT, background=C_BG, foreground=C_TEXT)
style.configure('TFrame', background=C_BG)
style.configure('Card.TFrame', background=C_CARD)
style.configure('TLabel', background=C_CARD, foreground=C_TEXT)
style.configure('Muted.TLabel', background=C_CARD, foreground=C_MUTED, font=('Segoe UI', 9))
style.configure('Section.TLabel', background=C_CARD, foreground=C_TEXT, font=FONT_H)
style.configure('TCombobox', padding=6, arrowsize=14)
style.map('TCombobox',
          fieldbackground=[('readonly', 'white'), ('disabled', C_BG)],
          foreground=[('disabled', C_MUTED)])

for name, bg, bg_dk in (
    ('Primary', C_PRIMARY, C_PRIMARY_DK),
    ('Second', C_SECOND, C_SECOND_DK),
    ('Danger', C_DANGER, C_DANGER_DK),
):
    style.configure(f'{name}.TButton', background=bg, foreground='white',
                    font=FONT_B, padding=(14, 9), borderwidth=0, focusthickness=0)
    style.map(f'{name}.TButton',
              background=[('disabled', '#cbd5e1'), ('active', bg_dk)],
              foreground=[('disabled', '#94a3b8')])
style.configure('TCheckbutton', background=C_BG, foreground=C_TEXT, font=FONT_B)
style.map('TCheckbutton', background=[('active', C_BG)])
style.configure('Ghost.TButton', background=C_CARD, foreground=C_MUTED,
                font=('Segoe UI', 9), padding=(8, 3), borderwidth=0)
style.map('Ghost.TButton', foreground=[('active', C_TEXT)], background=[('active', C_BG)])

# --- header
header = tk.Frame(window, bg=C_HEADER)
header.pack(fill='x')
tk.Label(header, text='Vinhomes Đặt Sân | VinCLub', font=FONT_T, bg=C_HEADER, fg='white'
         ).pack(anchor='w', padx=20, pady=(14, 0))
tk.Label(header, text='Tự động đặt sân bóng đá trên 2 thiết bị giả lập',
         font=('Segoe UI', 9), bg=C_HEADER, fg='#94a3b8'
         ).pack(anchor='w', padx=20, pady=(0, 14))

# --- thân
body = ttk.Frame(window)
body.pack(fill='both', expand=True, padx=16, pady=12)


def make_card(parent):
    outer = tk.Frame(parent, bg=C_BORDER)       # viền mảnh
    inner = ttk.Frame(outer, style='Card.TFrame', padding=14)
    inner.pack(fill='both', expand=True, padx=1, pady=1)
    return outer, inner


# card 1: chọn giờ
card1_o, card1 = make_card(body)
card1_o.pack(fill='x')
ttk.Label(card1, text='Khung giờ', style='Section.TLabel').grid(row=0, column=0, columnspan=2, sticky='w')
ttk.Label(card1, text='Mỗi thiết bị đặt một khung giờ khác nhau',
          style='Muted.TLabel').grid(row=1, column=0, columnspan=2, sticky='w', pady=(0, 10))

ttk.Label(card1, text='LD1 (emulator 1)').grid(row=2, column=0, sticky='w')
ttk.Label(card1, text='LD2 (emulator 2)').grid(row=2, column=1, sticky='w', padx=(12, 0))

combo1 = ttk.Combobox(card1, values=TIMES, state='readonly')
combo2 = ttk.Combobox(card1, values=TIMES, state='readonly')
combo1.grid(row=3, column=0, sticky='ew', pady=(4, 0))
combo2.grid(row=3, column=1, sticky='ew', pady=(4, 0), padx=(12, 0))

cfg = load_config()
ttk.Label(card1, text='Serial LD1').grid(row=4, column=0, sticky='w', pady=(12, 0))
ttk.Label(card1, text='Serial LD2').grid(row=4, column=1, sticky='w', padx=(12, 0), pady=(12, 0))
serial1 = ttk.Combobox(card1, postcommand=lam_moi_danh_sach)   # gõ tay được, ví dụ 127.0.0.1:5555
serial2 = ttk.Combobox(card1, postcommand=lam_moi_danh_sach)
serial1.set(cfg['LD1'])
serial2.set(cfg['LD2'])
serial1.grid(row=5, column=0, sticky='ew', pady=(4, 0))
serial2.grid(row=5, column=1, sticky='ew', pady=(4, 0), padx=(12, 0))
btn_scan = ttk.Button(card1, text='Quét thiết bị (adb)', style='Ghost.TButton',
                      command=quet_thiet_bi, cursor='hand2')
btn_scan.grid(row=6, column=1, sticky='e', pady=(6, 0))
card1.columnconfigure(0, weight=1)
card1.columnconfigure(1, weight=1)
combo1.bind('<<ComboboxSelected>>', update_combo2)
combo2.bind('<<ComboboxSelected>>', update_combo1)

# card 2: lịch
card2_o, card2 = make_card(body)
card2_o.pack(fill='x', pady=(12, 0))
ttk.Label(card2, text='Ngày đặt', style='Section.TLabel').pack(anchor='w', pady=(0, 8))
cal = Calendar(
    card2, selectmode='day', locale='vi_VN', date_pattern='dd/mm/yyyy',
    mindate=date.today(), firstweekday='monday', showweeknumbers=False,
    font=('Segoe UI', 9), background=C_PRIMARY, foreground='white',
    selectbackground=C_PRIMARY, selectforeground='white',
    headersbackground='#e0e7ff', headersforeground=C_TEXT,
    normalbackground='white', normalforeground=C_TEXT,
    weekendbackground='#f8fafc', weekendforeground=C_TEXT,
    othermonthbackground='#f1f5f9', othermonthwebackground='#f1f5f9',
    othermonthforeground=C_MUTED, othermonthweforeground=C_MUTED,
    bordercolor=C_BORDER,
)
cal.pack(fill='x')

# chế độ chạy thử
che_do_thu = tk.BooleanVar(value=False)
mode_row = ttk.Frame(body)
mode_row.pack(fill='x', pady=(12, 0))
chk_thu = ttk.Checkbutton(mode_row, text="Chạy thử (không bấm 'Xác nhận' cuối cùng)",
                          variable=che_do_thu, command=cap_nhat_nut, cursor='hand2')
chk_thu.pack(side='left')

# hàng nút
actions = ttk.Frame(body)
actions.pack(fill='x', pady=(6, 0))
btn_s501 = ttk.Button(actions, text='Đặt sân S501', style='Primary.TButton',
                      command=lambda: chay('s501'), cursor='hand2')
btn_masteri = ttk.Button(actions, text='Đặt sân Masteri', style='Second.TButton',
                         command=lambda: chay('masteri'), cursor='hand2')
btn_stop = ttk.Button(actions, text='Dừng', style='Danger.TButton',
                      command=dung, cursor='hand2', state='disabled')
btn_s501.pack(side='left', fill='x', expand=True)
btn_masteri.pack(side='left', fill='x', expand=True, padx=8)
btn_stop.pack(side='left')

# card 3: nhật ký
card3_o, card3 = make_card(body)
card3_o.pack(fill='both', expand=True, pady=(12, 0))
log_head = ttk.Frame(card3, style='Card.TFrame')
log_head.pack(fill='x')
ttk.Label(log_head, text='Nhật ký', style='Section.TLabel').pack(side='left')
ttk.Button(log_head, text='Xóa', style='Ghost.TButton', command=clear_log,
           cursor='hand2').pack(side='right')

log_box = ScrolledText(card3, height=7, font=FONT_LOG, relief='flat', borderwidth=0,
                       bg='#0f172a', fg='#e2e8f0', insertbackground='white',
                       padx=8, pady=6, state='disabled', wrap='word')
log_box.pack(fill='both', expand=True, pady=(8, 0))
log_box.tag_configure('time', foreground='#64748b')
log_box.tag_configure('info', foreground='#e2e8f0')
log_box.tag_configure('head', foreground='#93c5fd', font=('Consolas', 9, 'bold'))
log_box.tag_configure('ok', foreground='#4ade80')
log_box.tag_configure('warn', foreground='#fbbf24')
log_box.tag_configure('err', foreground='#f87171')

# --- thanh trạng thái
statusbar = tk.Frame(window, bg=C_CARD, highlightbackground=C_BORDER, highlightthickness=1)
statusbar.pack(fill='x', side='bottom')
status_dot = tk.Label(statusbar, text='●', bg=C_CARD, fg='#16a34a', font=('Segoe UI', 10))
status_dot.pack(side='left', padx=(12, 4), pady=6)
status_var = tk.StringVar(value='Sẵn sàng')
tk.Label(statusbar, textvariable=status_var, bg=C_CARD, fg=C_TEXT, font=('Segoe UI', 9)
         ).pack(side='left')
clock_var = tk.StringVar()
tk.Label(statusbar, textvariable=clock_var, bg=C_CARD, fg=C_MUTED, font=('Consolas', 9)
         ).pack(side='right', padx=12)
tk.Label(statusbar, text=f'Giờ chạy: {TARGET_TIME.strftime("%H:%M:%S")}  |',
         bg=C_CARD, fg=C_MUTED, font=('Segoe UI', 9)).pack(side='right')

poll_queue()
tick_clock()
window.after(500, quet_thiet_bi)   # tự quét thiết bị khi mở chương trình
window.mainloop()
