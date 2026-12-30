// Cat RaOke launcher for the installed program (Microsoft Store package): starts the program's own Python —
// python\pythonw.exe -m karaoke open (CatRaOke.exe: the Start menu tile) or ... start (CatRaOke-start.exe, built with
// /define:START: the package's startup task at sign-in) — and exits. Python itself decides the rest: an already
// running tray app just shows its panel (karaoke/control/tray.py launch / background).
// Compiled by tools/build_store.py with the C# compiler of the .NET Framework that every Windows 10/11 has.
using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

static class Launcher
{
    [STAThread]
    static int Main()
    {
#if START
        const string command = "start";
#else
        const string command = "open";
#endif
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string python = Path.Combine(root, "python", "pythonw.exe");
        try
        {
            var info = new ProcessStartInfo(python, "-m karaoke " + command)
            {
                WorkingDirectory = root,
                UseShellExecute = false,
            };
            Process.Start(info);
            return 0;
        }
        catch (Exception e)
        {
#if !START
            MessageBox.Show("Cat RaOke could not start:\n" + python + "\n\n" + e.Message, "Cat RaOke",
                            MessageBoxButtons.OK, MessageBoxIcon.Error);
#endif
            return 1;
        }
    }
}
