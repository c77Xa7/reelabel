// Installs Reelabel into Program Files, and removes it again. The same code makes ReelabelSetup.exe (with the
// program packed inside) and Uninstall.exe (without). It only ever deletes files that it put there itself.
using System; using System.Collections.Generic; using System.Diagnostics; using System.Drawing; using System.IO; using System.IO.Compression;
using System.Linq; using System.Reflection; using System.Runtime.InteropServices; using System.Threading; using System.Windows.Forms; using Microsoft.Win32;
[assembly: AssemblyTitle("Reelabel Setup")] [assembly: AssemblyProduct("Reelabel")] [assembly: AssemblyVersion("1.2.0.0")] [assembly: AssemblyFileVersion("1.2.0.0")]

static class Setup {
  const string App = "Reelabel", Version = "1.2", Key = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\Reelabel", List = "installed-files.txt";
  static string dir, menu, desk; static RegistryKey hive;
  [DllImport("kernel32", CharSet = CharSet.Unicode)] static extern bool MoveFileEx(string a, string b, int f);
  [DllImport("user32")] static extern bool SetProcessDPIAware();

  [STAThread] static int Main(string[] args) {
    SetProcessDPIAware(); Application.EnableVisualStyles(); Application.SetCompatibleTextRenderingDefault(false);
    bool quiet = args.Contains("/S"), payload = Payload() != null; int t = Array.IndexOf(args, "/test");
    dir = Path.Combine(Environment.GetEnvironmentVariable("ProgramW6432") ?? Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), App);
    menu = Environment.GetFolderPath(Environment.SpecialFolder.CommonPrograms); desk = Environment.GetFolderPath(Environment.SpecialFolder.CommonDesktopDirectory); hive = Registry.LocalMachine;
    if (t >= 0) { var r = args[t + 1]; dir = Path.Combine(r, App); menu = Path.Combine(r, "menu"); desk = Path.Combine(r, "desk"); Directory.CreateDirectory(menu); Directory.CreateDirectory(desk); hive = Registry.CurrentUser; }
    try {
      if (payload) { if (!quiet) { Application.Run(new Window()); return 0; } Install(args.Contains("/desktop"), null); return 0; }
      // the uninstaller cannot delete itself while running, so it carries on from a temporary copy
      if (!args.Contains("/go")) {
        if (!quiet && MessageBox.Show("Remove Reelabel from this computer?\n\nYour films, shows, settings and undo history are not touched.", App, MessageBoxButtons.OKCancel, MessageBoxIcon.Question) != DialogResult.OK) return 1;
        var d = Path.Combine(Path.GetTempPath(), "reelabel-" + Guid.NewGuid().ToString("N")); Directory.CreateDirectory(d); var c = Path.Combine(d, "Uninstall.exe"); File.Copy(Application.ExecutablePath, c);
        var p = Process.Start(new ProcessStartInfo(c, "/go " + string.Join(" ", args.Select(a => a.Contains(' ') ? "\"" + a + "\"" : a))) { UseShellExecute = false }); if (quiet) Environment.Exit(0); return 0;
      }
      Thread.Sleep(700); Remove(); MoveFileEx(Application.ExecutablePath, null, 4); MoveFileEx(Path.GetDirectoryName(Application.ExecutablePath), null, 4);
      if (!quiet) MessageBox.Show("Reelabel has been removed.", App, MessageBoxButtons.OK, MessageBoxIcon.Information); return 0;
    } catch (Exception e) { if (quiet) Console.Error.WriteLine(e); else MessageBox.Show(e.Message, App, MessageBoxButtons.OK, MessageBoxIcon.Warning); return 2; }
  }

  static Stream Payload() { return Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip"); }
  static bool Running() { return Process.GetProcessesByName(App).Any(p => { try { return p.MainModule.FileName.StartsWith(dir + "\\", StringComparison.OrdinalIgnoreCase); } catch { return false; } }); }

  static void Shortcut(string folder) {
    dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell")); dynamic s = shell.CreateShortcut(Path.Combine(folder, App + ".lnk"));
    s.TargetPath = Path.Combine(dir, App + ".exe"); s.WorkingDirectory = dir; s.Description = "Label your films and tidy your TV shows"; s.Save();
  }

  internal static void Install(bool desktop, Action<int> step) {
    if (Running()) throw new Exception("Reelabel is running. Close it, then press the button again.\n\nIf its icon is beside the clock, right-click it and choose Quit.");
    using (var zip = new ZipArchive(Payload())) {
      var files = zip.Entries.Where(e => e.Name != "").ToList(); RemoveFiles(); Directory.CreateDirectory(dir); int n = 0;
      File.WriteAllLines(Path.Combine(dir, List), files.Select(e => e.FullName.Replace('/', '\\')));      // written first, so a broken install can still be removed
      foreach (var e in files) { var p = Path.GetFullPath(Path.Combine(dir, e.FullName)); if (!p.StartsWith(dir + "\\", StringComparison.OrdinalIgnoreCase)) throw new Exception("Bad path in the installer"); Directory.CreateDirectory(Path.GetDirectoryName(p)); e.ExtractToFile(p, true); if (step != null) step(++n * 100 / files.Count); }
      Shortcut(menu); if (desktop) Shortcut(desk);
      using (var k = hive.CreateSubKey(Key)) {
        var un = "\"" + Path.Combine(dir, "Uninstall.exe") + "\""; k.SetValue("DisplayName", App); k.SetValue("DisplayVersion", Version); k.SetValue("DisplayIcon", Path.Combine(dir, App + ".exe")); k.SetValue("InstallLocation", dir);
        k.SetValue("UninstallString", un); k.SetValue("QuietUninstallString", un + " /S"); k.SetValue("NoModify", 1); k.SetValue("NoRepair", 1); k.SetValue("EstimatedSize", (int)(files.Sum(e => e.Length) / 1024));
      }
    }
  }

  static void RemoveFiles() {
    var list = Path.Combine(dir, List); if (!File.Exists(list)) return; var dirs = new HashSet<string>();
    foreach (var f in File.ReadAllLines(list).Concat(new[] { List })) {
      var p = Path.GetFullPath(Path.Combine(dir, f)); if (!p.StartsWith(dir + "\\", StringComparison.OrdinalIgnoreCase)) continue;
      for (int go = 0; ; go++) { try { File.Delete(p); break; } catch (DirectoryNotFoundException) { break; } catch (Exception) { if (go == 9) throw; Thread.Sleep(300); } }
      for (var d = Path.GetDirectoryName(p); d.Length >= dir.Length; d = Path.GetDirectoryName(d)) dirs.Add(d);
    }
    foreach (var d in dirs.OrderByDescending(x => x.Length)) if (Directory.Exists(d) && !Directory.EnumerateFileSystemEntries(d).Any()) Directory.Delete(d);
  }

  static void Remove() {
    if (Running()) throw new Exception("Reelabel is running. Close it, then try again.\n\nIf its icon is beside the clock, right-click it and choose Quit.");
    RemoveFiles(); foreach (var f in new[] { menu, desk }) File.Delete(Path.Combine(f, App + ".lnk")); hive.DeleteSubKeyTree(Key, false);
    using (var k = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Run", true)) {        // "Start with Windows", if it points at this copy
      var v = k == null ? null : k.GetValue(App) as string; if (v != null && v.StartsWith("\"" + dir + "\\", StringComparison.OrdinalIgnoreCase)) k.DeleteValue(App, false);
    }
  }

  class Window : Form {
    public Window() {
      Text = "Reelabel Setup"; Font = new Font("Segoe UI", 10f); AutoScaleDimensions = new SizeF(96, 96); AutoScaleMode = AutoScaleMode.Dpi; ClientSize = new Size(460, 250); FormBorderStyle = FormBorderStyle.FixedDialog; MaximizeBox = false; StartPosition = FormStartPosition.CenterScreen; BackColor = Color.White;
      var logo = (Bitmap)Image.FromStream(Assembly.GetExecutingAssembly().GetManifestResourceStream("logo.png")); Icon = Icon.FromHandle(new Bitmap(logo, 48, 48).GetHicon()); bool had = File.Exists(Path.Combine(dir, List));
      var pic = new PictureBox { Image = logo, SizeMode = PictureBoxSizeMode.Zoom, Bounds = new Rectangle(24, 24, 72, 72) };
      var head = new Label { Text = had ? "Update Reelabel" : "Install Reelabel", Font = new Font("Segoe UI Semibold", 17f), AutoSize = true, Location = new Point(110, 24) };
      var text = new Label { Text = "Version " + Version + ". It goes in " + dir + " and your Start menu.", Bounds = new Rectangle(112, 62, 330, 48) };
      var tick = new CheckBox { Text = "Add a desktop shortcut", Checked = true, AutoSize = true, Location = new Point(114, 118) };
      var bar = new ProgressBar { Bounds = new Rectangle(24, 160, 412, 12), Visible = false };
      var ok = new Button { Text = had ? "Update" : "Install", Bounds = new Rectangle(226, 196, 100, 34) }; var no = new Button { Text = "Cancel", Bounds = new Rectangle(336, 196, 100, 34) }; bool done = false;
      no.Click += delegate { Close(); };
      ok.Click += delegate {
        if (done) { Process.Start("explorer.exe", "\"" + Path.Combine(dir, App + ".exe") + "\""); Close(); return; }   // through Explorer, so Reelabel itself does not run as administrator
        ok.Enabled = no.Enabled = tick.Enabled = false; bar.Visible = true; bool desktop = tick.Checked;
        new Thread(() => {
          string err = null; try { Install(desktop, n => BeginInvoke((Action)(() => bar.Value = n))); } catch (Exception e) { err = e.Message; }
          Invoke((Action)(() => { no.Enabled = true; ok.Enabled = true; if (err != null) { tick.Enabled = true; bar.Visible = false; MessageBox.Show(this, err, App, MessageBoxButtons.OK, MessageBoxIcon.Warning); return; } done = true; head.Text = "Reelabel is installed"; text.Text = "Find it in your Start menu, or open it now."; tick.Visible = bar.Visible = false; ok.Text = "Open"; no.Text = "Close"; }));
        }) { IsBackground = false }.Start();
      };
      FormClosing += (s, e) => { if (!no.Enabled) e.Cancel = true; };
      Controls.AddRange(new Control[] { pic, head, text, tick, bar, ok, no }); AcceptButton = ok; CancelButton = no;
    }
  }
}
