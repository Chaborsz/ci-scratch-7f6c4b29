param(
    [Parameter(Mandatory=$true)][int]$TargetPid,
    [Parameter(Mandatory=$true)][string]$File1
)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Windows.Forms,UIAutomationClient,UIAutomationTypes
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class ExplorerDrag {
    [StructLayout(LayoutKind.Sequential)] public struct POINT { public int x,y; }
    [StructLayout(LayoutKind.Sequential)] public struct RECT { public int left,top,right,bottom; }
    [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h,IntPtr after,int x,int y,int cx,int cy,uint flags);
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h,int cmd);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
    [DllImport("user32.dll")] public static extern bool GetClientRect(IntPtr h,out RECT rect);
    [DllImport("user32.dll")] public static extern bool ClientToScreen(IntPtr h,ref POINT point);
    [DllImport("user32.dll")] public static extern IntPtr WindowFromPoint(POINT p);
    [DllImport("user32.dll")] public static extern IntPtr GetAncestor(IntPtr h,uint flags);
    [DllImport("user32.dll")] public static extern bool SetCursorPos(int x,int y);
    [DllImport("user32.dll")] public static extern void mouse_event(uint flags,uint dx,uint dy,uint data,UIntPtr extra);
    [DllImport("user32.dll")] public static extern void keybd_event(byte key,byte scan,uint flags,UIntPtr extra);
}
'@
$File1=(Resolve-Path -LiteralPath $File1).Path
$folder=Split-Path -Parent $File1
$name=Split-Path -Leaf $File1
$stem=[IO.Path]::GetFileNameWithoutExtension($File1)
$target=[IntPtr]::Zero
for($i=0;$i -lt 60 -and $target -eq [IntPtr]::Zero;$i++){
    $target=(Get-Process -Id $TargetPid).MainWindowHandle
    if($target -eq [IntPtr]::Zero){Start-Sleep -Milliseconds 250}
}
if($target -eq [IntPtr]::Zero){throw 'No headed target window'}
Start-Process explorer.exe -ArgumentList ('"'+$folder+'"')
$shell=New-Object -ComObject Shell.Application
$source=$null
for($i=0;$i -lt 60 -and !$source;$i++){
    foreach($window in @($shell.Windows())){
        try {
            if($window.Document.Folder.Self.Path -eq $folder){$source=$window;break}
        }catch{}
    }
    if(!$source){Start-Sleep -Milliseconds 250}
}
if(!$source){throw 'Real Explorer window unavailable in this desktop session'}
$hwnd=[IntPtr][long]$source.HWND
$area=[System.Windows.Forms.Screen]::PrimaryScreen.WorkingArea
$w=[Math]::Max(520,[int]($area.Width*.58))
$h=[Math]::Min(560,$area.Height-40)
[void][ExplorerDrag]::ShowWindow($target,9)
[void][ExplorerDrag]::SetWindowPos($target,[IntPtr]::Zero,($area.Right-$w-10),($area.Top+10),$w,$h,0x0040)
[void][ExplorerDrag]::ShowWindow($hwnd,9)
[void][ExplorerDrag]::SetWindowPos($hwnd,[IntPtr]::Zero,($area.Left+5),($area.Top+20),$w,$h,0x0040)
[void][ExplorerDrag]::SetForegroundWindow($hwnd)
Start-Sleep -Milliseconds 800
$item=$source.Document.Folder.ParseName($name)
if(!$item){throw 'Explorer namespace did not resolve fixture'}
# SVSI_SELECT | SVSI_DESELECTOTHERS | SVSI_ENSUREVISIBLE | SVSI_FOCUSED
$source.Document.SelectItem($item,29)
Start-Sleep -Milliseconds 500
$root=[System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
$start=$null
foreach($n in @($name,$stem)){
    $cond=New-Object System.Windows.Automation.PropertyCondition(
      [System.Windows.Automation.AutomationElement]::NameProperty,$n)
    $nodes=$root.FindAll([System.Windows.Automation.TreeScope]::Descendants,$cond)
    foreach($node in $nodes){
        $r=$node.Current.BoundingRectangle
        if(!$r.IsEmpty -and $r.Width -gt 5 -and $r.Height -gt 5 -and !$node.Current.IsOffscreen){
            $pt=New-Object ExplorerDrag+POINT
            $pt.x=[int]($r.Left+$r.Width/2);$pt.y=[int]($r.Top+$r.Height/2)
            if([ExplorerDrag]::GetAncestor([ExplorerDrag]::WindowFromPoint($pt),2) -eq $hwnd){
                $start=$pt;break
            }
        }
    }
    if($null -ne $start){break}
}
if($null -eq $start){throw 'Explorer fixture is not visibly selectable'}
$rect=New-Object ExplorerDrag+RECT
if(![ExplorerDrag]::GetClientRect($target,[ref]$rect)){throw 'GetClientRect failed'}
$end=New-Object ExplorerDrag+POINT
$end.x=[int](($rect.right-$rect.left)*.85)
$end.y=[int](($rect.bottom-$rect.top)*.67)
if(![ExplorerDrag]::ClientToScreen($target,[ref]$end)){throw 'ClientToScreen failed'}
if([ExplorerDrag]::GetAncestor([ExplorerDrag]::WindowFromPoint($end),2) -ne $target){
    throw 'Target drop coordinate is covered by another window'
}
try {
    [void][ExplorerDrag]::SetCursorPos($start.x,$start.y)
    Start-Sleep -Milliseconds 200
    [ExplorerDrag]::mouse_event(2,0,0,0,[UIntPtr]::Zero)
    Start-Sleep -Milliseconds 150
    [ExplorerDrag]::keybd_event(17,0,0,[UIntPtr]::Zero)
    for($i=1;$i -le 20;$i++){
        [void][ExplorerDrag]::SetCursorPos(
          [int]($start.x+($end.x-$start.x)*$i/20),
          [int]($start.y+($end.y-$start.y)*$i/20))
        Start-Sleep -Milliseconds 60
    }
    Start-Sleep -Milliseconds 1000
}finally{
    [ExplorerDrag]::mouse_event(4,0,0,0,[UIntPtr]::Zero)
    [ExplorerDrag]::keybd_event(17,0,2,[UIntPtr]::Zero)
}
Start-Sleep -Milliseconds 500
Write-Output 'Real Explorer mouse drag completed; DOM must independently verify delivery.'
