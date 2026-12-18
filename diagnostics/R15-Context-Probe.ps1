param([string]$OutputPath)
$ErrorActionPreference = 'Stop'

Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text;

public static class R15Native
{
    [StructLayout(LayoutKind.Sequential)]
    public struct RECT { public int Left, Top, Right, Bottom; }

    public delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);

    [DllImport("kernel32.dll", SetLastError=true)]
    static extern IntPtr OpenProcess(uint access, bool inherit, uint processId);
    [DllImport("kernel32.dll", SetLastError=true)]
    static extern bool CloseHandle(IntPtr handle);
    [DllImport("kernel32.dll", SetLastError=true)]
    static extern IntPtr LocalFree(IntPtr handle);
    [DllImport("advapi32.dll", SetLastError=true)]
    static extern bool OpenProcessToken(IntPtr process, uint access, out IntPtr token);
    [DllImport("advapi32.dll", SetLastError=true)]
    static extern bool GetTokenInformation(IntPtr token, int infoClass, IntPtr buffer, int bufferLength, out int returnLength);
    [DllImport("advapi32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern bool ConvertSidToStringSid(IntPtr sid, out IntPtr stringSid);

    [DllImport("user32.dll")]
    public static extern bool EnumWindows(EnumWindowsProc callback, IntPtr lParam);
    [DllImport("user32.dll", SetLastError=true)]
    public static extern bool IsWindowVisible(IntPtr hWnd);
    [DllImport("user32.dll", SetLastError=true)]
    public static extern bool GetWindowRect(IntPtr hWnd, out RECT rect);
    [DllImport("user32.dll", SetLastError=true)]
    public static extern bool GetClientRect(IntPtr hWnd, out RECT rect);
    [DllImport("user32.dll", SetLastError=true)]
    public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out int processId);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)]
    public static extern int GetClassName(IntPtr hWnd, StringBuilder text, int maxCount);
    [DllImport("user32.dll")]
    public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll", SetLastError=true)]
    public static extern uint GetDpiForWindow(IntPtr hWnd);
    [DllImport("user32.dll", SetLastError=true)]
    static extern IntPtr GetWindowDpiAwarenessContext(IntPtr hWnd);
    [DllImport("user32.dll", SetLastError=true)]
    static extern int GetAwarenessFromDpiAwarenessContext(IntPtr context);
    [DllImport("user32.dll", SetLastError=true)]
    static extern uint GetDpiForSystem();
    [DllImport("user32.dll")]
    public static extern int GetSystemMetrics(int index);

    public static string DpiAwareness(IntPtr hWnd)
    {
        try {
            int a = GetAwarenessFromDpiAwarenessContext(GetWindowDpiAwarenessContext(hWnd));
            if (a == 0) return "unaware";
            if (a == 1) return "system";
            if (a == 2) return "per-monitor";
            return "unknown";
        } catch { return "unavailable"; }
    }

    public static uint SystemDpi()
    {
        try { return GetDpiForSystem(); } catch { return 0; }
    }

    public static string TokenSummary(int processId)
    {
        IntPtr process = IntPtr.Zero, token = IntPtr.Zero, buffer = IntPtr.Zero, sidText = IntPtr.Zero;
        try {
            process = OpenProcess(0x1000, false, (uint)processId); // QUERY_LIMITED_INFORMATION
            if (process == IntPtr.Zero) return "unavailable";
            if (!OpenProcessToken(process, 0x0008, out token)) return "unavailable";

            int length;
            GetTokenInformation(token, 20, IntPtr.Zero, 0, out length);
            if (length <= 0) return "unavailable";
            buffer = Marshal.AllocHGlobal(length);
            if (!GetTokenInformation(token, 20, buffer, length, out length))
                return "unavailable";
            bool elevated = Marshal.ReadInt32(buffer) != 0;
            Marshal.FreeHGlobal(buffer); buffer = IntPtr.Zero;

            GetTokenInformation(token, 25, IntPtr.Zero, 0, out length);
            if (length <= 0)
                return "elevated=" + elevated.ToString().ToLowerInvariant() + ";integrity=unavailable";
            buffer = Marshal.AllocHGlobal(length);
            if (!GetTokenInformation(token, 25, buffer, length, out length))
                return "elevated=" + elevated.ToString().ToLowerInvariant() + ";integrity=unavailable";
            IntPtr sid = Marshal.ReadIntPtr(buffer);
            if (!ConvertSidToStringSid(sid, out sidText))
                return "elevated=" + elevated.ToString().ToLowerInvariant() + ";integrity=unavailable";
            string value = Marshal.PtrToStringUni(sidText);
            string[] parts = value.Split('-');
            int rid = Int32.Parse(parts[parts.Length - 1]);
            string level = rid >= 0x4000 ? "system" :
                rid >= 0x3000 ? "high" :
                rid >= 0x2100 ? "medium-plus" :
                rid >= 0x2000 ? "medium" : "low";
            return "elevated=" + elevated.ToString().ToLowerInvariant() +
                ";integrity=" + level + ";rid=" + rid.ToString();
        } catch { return "unavailable"; }
        finally {
            if (sidText != IntPtr.Zero) LocalFree(sidText);
            if (buffer != IntPtr.Zero) Marshal.FreeHGlobal(buffer);
            if (token != IntPtr.Zero) CloseHandle(token);
            if (process != IntPtr.Zero) CloseHandle(process);
        }
    }
}
'@

function Get-WindowRecord([IntPtr]$Handle) {
    $pidValue = 0
    [void][R15Native]::GetWindowThreadProcessId($Handle, [ref]$pidValue)
    $classText = [System.Text.StringBuilder]::new(256)
    [void][R15Native]::GetClassName($Handle, $classText, $classText.Capacity)
    $rect = New-Object R15Native+RECT
    $client = New-Object R15Native+RECT
    $hasRect = [R15Native]::GetWindowRect($Handle, [ref]$rect)
    $hasClient = [R15Native]::GetClientRect($Handle, [ref]$client)
    $dpi = $null
    try { $dpi = [R15Native]::GetDpiForWindow($Handle) } catch {}
    [pscustomobject]@{
        hwnd = ('0x{0:X}' -f $Handle.ToInt64())
        pid = $pidValue
        class = $classText.ToString()
        visible = [R15Native]::IsWindowVisible($Handle)
        dpi = $dpi
        dpi_awareness = [R15Native]::DpiAwareness($Handle)
        rect = if ($hasRect) { @($rect.Left,$rect.Top,$rect.Right,$rect.Bottom) } else { $null }
        client_size = if ($hasClient) { @($client.Right,$client.Bottom) } else { $null }
    }
}

$ErrorActionPreference = 'Continue'
$candidates = @(Get-Process -ErrorAction SilentlyContinue | Where-Object {
    $_.ProcessName -ieq 'servoshell' -or
    $_.ProcessName -like 'ChatGPT Portable Rust*' -or
    $_.ProcessName -ieq 'explorer'
})
$script:R15Tracked = @{}
foreach ($p in $candidates) { $script:R15Tracked[[int]$p.Id] = $true }
$script:R15Windows = [System.Collections.ArrayList]::new()
$callback = [R15Native+EnumWindowsProc]{
    param([IntPtr]$hWnd, [IntPtr]$lParam)
    try {
        $row = Get-WindowRecord $hWnd
        if ($script:R15Tracked.ContainsKey([int]$row.pid)) {
            [void]$script:R15Windows.Add($row)
        }
    } catch {}
    return $true
}
[void][R15Native]::EnumWindows($callback, [IntPtr]::Zero)

$processRows = foreach ($p in $candidates) {
    $session = $null
    try { $session = [int]$p.SessionId } catch {}
    [pscustomobject]@{
        name = $p.ProcessName
        pid = [int]$p.Id
        session_id = $session
        token = [R15Native]::TokenSummary([int]$p.Id)
    }
}
$os = [ordered]@{ version=[Environment]::OSVersion.Version.ToString(); build=$null; caption=$null }
try {
    $osReg = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion'
    $os.build = [string]$osReg.CurrentBuildNumber
    $os.caption = [string]$osReg.ProductName
} catch {}
$foreground = Get-WindowRecord ([R15Native]::GetForegroundWindow())
$servoProcesses = @($processRows | Where-Object { $_.name -ieq 'servoshell' })
$explorerProcesses = @($processRows | Where-Object { $_.name -ieq 'explorer' })
$servoIds = @($servoProcesses | ForEach-Object { $_.pid })
$explorerIds = @($explorerProcesses | ForEach-Object { $_.pid })
$servoWindows = @($script:R15Windows | Where-Object { $_.pid -in $servoIds -and $_.visible })
$explorerWindows = @($script:R15Windows | Where-Object { $_.pid -in $explorerIds -and $_.visible })
$captureStatus = if (!$servoProcesses.Count) { 'servo_process_not_found' }
    elseif (!$servoWindows.Count) { 'servo_window_not_found' }
    elseif (!$explorerProcesses.Count) { 'explorer_process_not_found' }
    else { 'ready' }
$report = [ordered]@{
    captured_utc = [DateTime]::UtcNow.ToString('o')
    capture_status = $captureStatus
    os = $os
    display = [ordered]@{
        primary_width=[R15Native]::GetSystemMetrics(0)
        primary_height=[R15Native]::GetSystemMetrics(1)
        system_dpi=[R15Native]::SystemDpi()
    }
    foreground = $foreground
    processes = @($processRows)
    visible_windows = @($script:R15Windows)
    detected_counts = [ordered]@{
        servoshell_processes=$servoProcesses.Count
        servoshell_visible_windows=$servoWindows.Count
        explorer_processes=$explorerProcesses.Count
        explorer_visible_windows=$explorerWindows.Count
    }
}
if ([string]::IsNullOrWhiteSpace($OutputPath)) {
    $OutputPath = Join-Path $PSScriptRoot ("R15-Context-" + (Get-Date -Format 'yyyyMMdd-HHmmss') + ".json")
}
$report | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $OutputPath -Encoding UTF8
Write-Output "Saved redacted context report: $OutputPath"
Write-Output ($report | ConvertTo-Json -Depth 6)

