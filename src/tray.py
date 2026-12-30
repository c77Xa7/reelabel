"""The icon beside the clock, shown while Reelabel watches folders with its window closed. Uses the .NET parts that the window already needs."""
import threading


class Tray:
    def __init__(self, name, icon, on_open, on_quit):
        import clr
        clr.AddReference('System.Windows.Forms'); clr.AddReference('System.Drawing')
        import System.Windows.Forms as W
        from System.Drawing import Icon
        from System.Threading import ApartmentState, Thread, ThreadStart
        self.icon, ready, self.failed = None, threading.Event(), None

        def run():
            try:
                self.context = W.ApplicationContext(); i = self.icon = W.NotifyIcon(); i.Icon = Icon(icon); i.Text = name; m = W.ContextMenuStrip()
                m.Items.Add(f'Open {name}').Click += lambda s, e: self.later(on_open)
                m.Items.Add('Quit').Click += lambda s, e: self.later(on_quit)
                i.ContextMenuStrip = m; i.DoubleClick += lambda s, e: self.later(on_open); i.BalloonTipClicked += lambda s, e: self.later(on_open); i.Visible = True
            except Exception as e: self.failed = e
            ready.set()
            if not self.failed: W.Application.Run(self.context)
        self.name, self.kinds = name, W.ToolTipIcon; t = Thread(ThreadStart(run)); t.SetApartmentState(ApartmentState.STA); t.IsBackground = True; t.Start(); ready.wait(20)
        if self.failed or not self.icon: raise RuntimeError(f'no tray icon: {self.failed}')

    @staticmethod
    def later(job): threading.Thread(target=job, daemon=True).start()       # never hold up the icon's own thread

    def tell(self, text): self.icon.ShowBalloonTip(6000, self.name, text[:250], getattr(self.kinds, 'None'))

    def close(self):
        if self.icon: self.icon.Visible = False; self.icon.Dispose(); self.icon = None; self.context.ExitThread()
