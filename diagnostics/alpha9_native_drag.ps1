param(
    [Parameter(Mandatory=$true)][int]$TargetPid,
    [Parameter(Mandatory=$true)][string]$File1,
    [Parameter(Mandatory=$true)][string]$File2
)
$ErrorActionPreference = 'Stop'
Add-Type -ReferencedAssemblies System.Windows.Forms,System.Drawing -TypeDefinition @'
using System;
using System.Diagnostics;
using System.Drawing;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;

public static class NativeDragFixture {
    [StructLayout(LayoutKind.Sequential)]
    private struct RECT { public int left, top, right, bottom; }
    [StructLayout(LayoutKind.Sequential)]
    private struct POINT { public int x, y; }
    [DllImport("user32.dll")] private static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int w, int hgt, uint flags);
    [DllImport("user32.dll")] private static extern bool ShowWindow(IntPtr h, int cmd);
    [DllImport("user32.dll")] private static extern bool SetForegroundWindow(IntPtr h);
    [DllImport("user32.dll")] private static extern bool GetClientRect(IntPtr h, out RECT rect);
    [DllImport("user32.dll")] private static extern bool ClientToScreen(IntPtr h, ref POINT point);
    [DllImport("user32.dll")] private static extern bool SetCursorPos(int x, int y);
    [DllImport("user32.dll")] private static extern void mouse_event(uint flags, uint dx, uint dy, uint data, UIntPtr extra);
    private const uint LeftDown = 0x0002, LeftUp = 0x0004;
    public static void Run(int pid, string f1, string f2) {
        IntPtr target = IntPtr.Zero;
        using (Process process = Process.GetProcessById(pid)) {
            for (int i=0; i<60 && target==IntPtr.Zero; i++) {
                process.Refresh();
                target=process.MainWindowHandle;
                if(target==IntPtr.Zero) Thread.Sleep(250);
            }
        }
        if(target==IntPtr.Zero) throw new Exception("No headed Servo window");
        Rectangle area=Screen.PrimaryScreen.WorkingArea;
        ShowWindow(target, 9);
        if(!SetWindowPos(target, IntPtr.Zero, area.Left+20, area.Top+20,
            Math.Min(720,area.Width-40),Math.Min(520,area.Height-40),0x0040))
            throw new Exception("SetWindowPos failed");
        Thread.Sleep(700);
        RECT rect;
        POINT end = new POINT();
        if(!GetClientRect(target,out rect)) throw new Exception("GetClientRect failed");
        end.x=(rect.right-rect.left)/2; end.y=(rect.bottom-rect.top)*2/3;
        if(!ClientToScreen(target,ref end)) throw new Exception("ClientToScreen failed");

        DragDropEffects result=DragDropEffects.None;
        bool started=false;
        using(Form form = new Form()) {
            form.Text="Native OLE test source";
            form.StartPosition=FormStartPosition.Manual;
            form.Location=new Point(area.Left+35,area.Top+35);
            form.ClientSize=new Size(120,70);
            form.TopMost=true;
            form.MouseDown += delegate(object sender,MouseEventArgs args) {
                if(args.Button!=MouseButtons.Left || started) return;
                started=true;
                DataObject data=new DataObject();
                data.SetData(DataFormats.FileDrop,new string[]{f1,f2});
                result=form.DoDragDrop(data,DragDropEffects.Copy);
                form.Close();
            };
            form.Shown += delegate {
                form.Activate();
                SetForegroundWindow(form.Handle);
                Point start=form.PointToScreen(new Point(40,35));
                Thread sender=new Thread(delegate() {
                    Thread.Sleep(500);
                    SetCursorPos(start.X,start.Y);
                    Thread.Sleep(120);
                    mouse_event(LeftDown,0,0,0,UIntPtr.Zero);
                    Thread.Sleep(250);
                    for(int i=1;i<=12;i++) {
                        SetCursorPos(start.X+(end.x-start.X)*i/12,start.Y+(end.y-start.Y)*i/12);
                        Thread.Sleep(55);
                    }
                    Thread.Sleep(1000);
                    mouse_event(LeftUp,0,0,0,UIntPtr.Zero);
                });
                sender.IsBackground=true;
                sender.Start();
            };
            Application.Run(form);
        }
        if(!started) throw new Exception("OLE source did not start");
        Console.WriteLine("OLE DoDragDrop result: "+result);
        if((result & DragDropEffects.Copy)==0) throw new Exception("OLE drag did not complete with copy");
    }
}
'@
[NativeDragFixture]::Run($TargetPid, $File1, $File2)
