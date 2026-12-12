// Minimal native tray app (pure Win32 FFI, no crates): the idle floor for a native SSH Vault rewrite.
// Same idle duties as SSH Vault in the tray: icon + tooltip, right-click menu, a hidden window, message loop.
// Build: rustc -O -C panic=abort tray_win32.rs -o tray_win32.exe
#![windows_subsystem = "windows"]
use std::ptr::null_mut;

type HWND = *mut core::ffi::c_void;
type HANDLE = *mut core::ffi::c_void;
#[repr(C)] struct WNDCLASSW { style: u32, proc_: extern "system" fn(HWND, u32, usize, isize) -> isize, cls: i32, wnd: i32,
    inst: HANDLE, icon: HANDLE, cursor: HANDLE, bg: HANDLE, menu: *const u16, name: *const u16 }
#[repr(C)] struct MSG { hwnd: HWND, msg: u32, w: usize, l: isize, time: u32, x: i32, y: i32, priv_: u32 }
#[repr(C)] struct POINT { x: i32, y: i32 }
#[repr(C)] struct NOTIFYICONDATAW { cb: u32, hwnd: HWND, id: u32, flags: u32, cbmsg: u32, icon: HANDLE, tip: [u16; 128],
    state: u32, mask: u32, info: [u16; 256], ver: u32, title: [u16; 64], infoflags: u32, guid: [u8; 16], balloon: HANDLE }

#[link(name = "user32")] extern "system" {
    fn RegisterClassW(c: *const WNDCLASSW) -> u16;
    fn CreateWindowExW(ex: u32, c: *const u16, n: *const u16, s: u32, x: i32, y: i32, w: i32, h: i32, p: HWND, m: HANDLE, i: HANDLE, l: HANDLE) -> HWND;
    fn DefWindowProcW(h: HWND, m: u32, w: usize, l: isize) -> isize;
    fn GetMessageW(m: *mut MSG, h: HWND, a: u32, b: u32) -> i32;
    fn TranslateMessage(m: *const MSG) -> i32;
    fn DispatchMessageW(m: *const MSG) -> isize;
    fn LoadIconW(i: HANDLE, n: *const u16) -> HANDLE;
    fn CreatePopupMenu() -> HANDLE;
    fn AppendMenuW(m: HANDLE, f: u32, id: usize, t: *const u16) -> i32;
    fn TrackPopupMenu(m: HANDLE, f: u32, x: i32, y: i32, r: i32, h: HWND, rc: *const u8) -> i32;
    fn DestroyMenu(m: HANDLE) -> i32;
    fn GetCursorPos(p: *mut POINT) -> i32;
    fn SetForegroundWindow(h: HWND) -> i32;
    fn PostQuitMessage(c: i32);
}
#[link(name = "shell32")] extern "system" { fn Shell_NotifyIconW(m: u32, d: *mut NOTIFYICONDATAW) -> i32; }
#[link(name = "kernel32")] extern "system" { fn GetModuleHandleW(n: *const u16) -> HANDLE; }

fn w(s: &str) -> Vec<u16> { s.encode_utf16().chain(Some(0)).collect() }
const WM_TRAY: u32 = 0x8001;

extern "system" fn wndproc(h: HWND, m: u32, wp: usize, lp: isize) -> isize {
    unsafe {
        if m == WM_TRAY && lp as u32 == 0x0205 {           // WM_RBUTTONUP
            let menu = CreatePopupMenu();
            for (i, t) in ["Open SSH Vault", "Quick Connect…", "Lock Vault", "Exit"].iter().enumerate() {
                AppendMenuW(menu, 0, i + 1, w(t).as_ptr());
            }
            let mut p = POINT { x: 0, y: 0 };
            GetCursorPos(&mut p);
            SetForegroundWindow(h);
            let cmd = TrackPopupMenu(menu, 0x100, p.x, p.y, 0, h, null_mut());
            DestroyMenu(menu);
            if cmd == 4 { PostQuitMessage(0); }
            return 0;
        }
        DefWindowProcW(h, m, wp, lp)
    }
}

fn main() {
    unsafe {
        let inst = GetModuleHandleW(null_mut());
        let cls = w("SSHVaultProbe");
        let wc = WNDCLASSW { style: 0, proc_: wndproc, cls: 0, wnd: 0, inst, icon: null_mut(), cursor: null_mut(),
                             bg: null_mut(), menu: null_mut(), name: cls.as_ptr() };
        RegisterClassW(&wc);
        let hwnd = CreateWindowExW(0, cls.as_ptr(), cls.as_ptr(), 0, 0, 0, 0, 0, null_mut(), null_mut(), inst, null_mut());
        let mut nid: NOTIFYICONDATAW = std::mem::zeroed();
        nid.cb = std::mem::size_of::<NOTIFYICONDATAW>() as u32;
        nid.hwnd = hwnd; nid.id = 1; nid.flags = 1 | 2 | 4; nid.cbmsg = WM_TRAY;
        nid.icon = LoadIconW(null_mut(), 32512 as *const u16);
        for (i, c) in "SSH Vault (probe)".encode_utf16().enumerate() { nid.tip[i] = c; }
        Shell_NotifyIconW(0, &mut nid);
        let mut msg: MSG = std::mem::zeroed();
        while GetMessageW(&mut msg, null_mut(), 0, 0) > 0 { TranslateMessage(&msg); DispatchMessageW(&msg); }
        Shell_NotifyIconW(2, &mut nid);
    }
}
