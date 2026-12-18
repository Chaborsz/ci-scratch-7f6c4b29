param(
    [Parameter(Mandatory=$true)][int]$TargetPid,
    [Parameter(Mandatory=$true)][string]$File1,
    [switch]$VerifyHoverPixel,
    [switch]$NoCopyModifier
)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Windows.Forms,UIAutomationClient,UIAutomationTypes
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class ExplorerDrag {
    [StructLayout(LayoutKind.Sequential)] public struct POINT { public int x,y; }
    [StructLayout(LayoutKind.Sequential)] public struct RECT { public int left,top,right,bottom; }
    [DllImport("user32.dll")] public static extern bool SetProcessDpiAwarenessContext(IntPtr context);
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
# UI Automation rectangles are physical pixels; avoid DPI-virtualized Win32 coordinates.
try { [void][ExplorerDrag]::SetProcessDpiAwarenessContext([IntPtr](-4)) } catch {}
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
$w=[int](($area.Width-24)/2)
$h=[Math]::Min(620,$area.Height-40)
if($w -lt 460 -or $h -lt 380){throw 'Desktop too small for independent Explorer and target windows'}
[void][ExplorerDrag]::ShowWindow($target,9)
[void][ExplorerDrag]::SetWindowPos($target,[IntPtr]::Zero,($area.Right-$w-10),($area.Top+10),$w,$h,0x0040)
[void][ExplorerDrag]::ShowWindow($hwnd,9)
[void][ExplorerDrag]::SetWindowPos($hwnd,[IntPtr]::Zero,($area.Left+5),($area.Top+20),$w,$h,0x0040)
[void][ExplorerDrag]::SetForegroundWindow($hwnd)
# Choose an icon view instead of relying on a previous folder's Details layout.
try { $source.Document.CurrentViewMode=1 } catch {}
Start-Sleep -Milliseconds 800
$start=$null
$seen=0
for($attempt=0;$attempt -lt 25 -and $null -eq $start;$attempt++){
    try {
        $item=$source.Document.Folder.ParseName($name)
        if(!$item){Start-Sleep -Milliseconds 350;continue}
        # Select, deselect others, ensure visible and focus.
        $source.Document.SelectItem($item,29)
        Start-Sleep -Milliseconds 350
        $root=[System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
        $nodes=@()
        # Actual display name may differ from basename due to extension settings.
        foreach($n in @($name,$stem,[string]$item.Name) | Select-Object -Unique){
            if(!$n){continue}
            $cond=New-Object System.Windows.Automation.PropertyCondition(
                [System.Windows.Automation.AutomationElement]::NameProperty,$n)
            foreach($node in $root.FindAll([System.Windows.Automation.TreeScope]::Descendants,$cond)){
                $nodes+=,$node
            }
        }
        # A selected UIA file item is accepted only if Explorer COM confirms
        # the exact fixture is the sole selected file.
        $selected=$source.Document.SelectedItems()
        if($selected.Count -eq 1 -and [string]$selected.Item(0).Path -eq $File1){
            $focused=[System.Windows.Automation.AutomationElement]::FocusedElement
            if($focused){$nodes+=,$focused}
            $selCond=New-Object System.Windows.Automation.PropertyCondition(
              [System.Windows.Automation.SelectionItemPattern]::IsSelectedProperty,$true)
            foreach($node in $root.FindAll([System.Windows.Automation.TreeScope]::Descendants,$selCond)){
                $nodes+=,$node
            }
        }
        foreach($node in $nodes){
            try{
                $type=$node.Current.ControlType
                if($type -ne [System.Windows.Automation.ControlType]::ListItem -and
                   $type -ne [System.Windows.Automation.ControlType]::DataItem){continue}
                $r=$node.Current.BoundingRectangle
                if($r.IsEmpty -or $r.Width -le 5 -or $r.Height -le 5 -or $node.Current.IsOffscreen){continue}
                $seen++
                # Avoid the centre of a full-width Details row; choose the icon/name region first.
                foreach($fraction in @(0.15,0.35,0.5)){
                    $pt=New-Object ExplorerDrag+POINT
                    $pt.x=[int]($r.Left+[Math]::Max(3,$r.Width*$fraction))
                    $pt.y=[int]($r.Top+$r.Height/2)
                    if([ExplorerDrag]::GetAncestor([ExplorerDrag]::WindowFromPoint($pt),2) -eq $hwnd){
                        $start=$pt;break
                    }
                }
                if($null -ne $start){break}
            }catch{}
        }
    }catch{ Write-Output ('Explorer selection retry: '+$_.Exception.GetType().Name) }
    if($null -eq $start){Start-Sleep -Milliseconds 250}
}
if($null -eq $start){throw "Explorer fixture is not visibly selectable after retries; visible candidate count=$seen"}
Write-Output "Explorer fixture selected and visible; candidates=$seen"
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
    if(!$NoCopyModifier){[ExplorerDrag]::keybd_event(17,0,0,[UIntPtr]::Zero)}
    for($i=1;$i -le 20;$i++){
        [void][ExplorerDrag]::SetCursorPos(
          [int]($start.x+($end.x-$start.x)*$i/20),
          [int]($start.y+($end.y-$start.y)*$i/20))
        Start-Sleep -Milliseconds 60
    }
    if($VerifyHoverPixel){
        # Sample the real displayed client region while the mouse button is still down.
        # The fixture alone sets the distinctive green background during native hover.
        Add-Type -AssemblyName System.Drawing
        $sample=New-Object ExplorerDrag+POINT
        $sample.x=[int](($rect.right-$rect.left)*.50)
        $sample.y=[int](($rect.bottom-$rect.top)*.50)
        if(![ExplorerDrag]::ClientToScreen($target,[ref]$sample)){throw 'Sample coordinate failed'}
        $bitmap=New-Object System.Drawing.Bitmap(1,1)
        $graphics=[System.Drawing.Graphics]::FromImage($bitmap)
        $visible=$false
        try {
            for($attempt=0;$attempt -lt 24;$attempt++){
                $graphics.CopyFromScreen($sample.x,$sample.y,0,0,$bitmap.Size)
                $pixel=$bitmap.GetPixel(0,0)
                if([Math]::Abs($pixel.R-25) -le 10 -and [Math]::Abs($pixel.G-164) -le 10 -and [Math]::Abs($pixel.B-109) -le 10){
                    $visible=$true;break
                }
                Start-Sleep -Milliseconds 125
            }
        }finally{
            $graphics.Dispose()
            $bitmap.Dispose()
        }
        if(!$visible){throw 'Hover indicator never appeared on screen before release'}
        Write-Output 'PASS: hover indicator visible on screen before mouse release'
        Start-Sleep -Milliseconds 500
    }else{
        Start-Sleep -Milliseconds 1000
    }
}finally{
    [ExplorerDrag]::mouse_event(4,0,0,0,[UIntPtr]::Zero)
    if(!$NoCopyModifier){[ExplorerDrag]::keybd_event(17,0,2,[UIntPtr]::Zero)}
}
Start-Sleep -Milliseconds 500
Write-Output 'Real Explorer mouse drag completed; DOM must independently verify delivery.'
# Close only the Explorer window opened for this isolated fixture.
try { $source.Quit() } catch {}
