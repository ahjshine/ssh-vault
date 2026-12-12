// Minimal .NET Framework WinForms tray app: the idle floor for a C#/.NET rewrite (WinForms is the lightest .NET UI).
// Same idle duties as SSH Vault in the tray: icon + tooltip, right-click menu, message loop.
// Build: %WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe /target:winexe /o+ tray_winforms.cs
using System;
using System.Drawing;
using System.Windows.Forms;

static class Probe {
    [STAThread]
    static void Main() {
        var menu = new ContextMenuStrip();
        foreach (var t in new[] { "Open SSH Vault", "Quick Connect…", "Lock Vault" }) menu.Items.Add(t);
        menu.Items.Add("Exit", null, (s, e) => Application.Exit());
        var icon = new NotifyIcon { Icon = SystemIcons.Shield, Text = "SSH Vault (probe)", ContextMenuStrip = menu, Visible = true };
        Application.Run();
        icon.Visible = false;
    }
}
