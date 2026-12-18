param(
  [string]$TitleLike = 'DOSBox-X',
  [string]$Out = 'D:\Lab\HeadlessRetro\work\richw\win.png'
)
Add-Type -AssemblyName System.Drawing
Add-Type @"
using System;
using System.Runtime.InteropServices;
public static class HrcWin {
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern IntPtr FindWindow(string cls, string title);
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr hWnd, out RECT r);
  [DllImport("user32.dll")] public static extern bool GetClientRect(IntPtr hWnd, out RECT r);
  [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr hWnd, IntPtr hdc, uint flags);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int cmd);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr hWnd);
}
"@
$proc = Get-Process dosbox-x -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowHandle -ne 0 } | Select-Object -First 1
if (-not $proc) { Write-Output 'no dosbox-x window'; exit 1 }
$h = $proc.MainWindowHandle
Write-Output "hwnd=$h title=$($proc.MainWindowTitle) responding=$($proc.Responding) iconic=$([HrcWin]::IsIconic($h)) visible=$([HrcWin]::IsWindowVisible($h))"
$wr = New-Object HrcWin+RECT
[HrcWin]::GetWindowRect($h, [ref]$wr) | Out-Null
Write-Output "rect=$($wr.Left),$($wr.Top) - $($wr.Right),$($wr.Bottom)"
$w = $wr.Right - $wr.Left; $ht = $wr.Bottom - $wr.Top
if ($w -lt 10 -or $ht -lt 10) { Write-Output 'bad rect'; exit 2 }
$bmp = New-Object System.Drawing.Bitmap $w, $ht
$g = [System.Drawing.Graphics]::FromImage($bmp)
$hdc = $g.GetHdc()
$ok = [HrcWin]::PrintWindow($h, $hdc, 2)
$g.ReleaseHdc($hdc); $g.Dispose()
if (-not $ok) { Write-Output 'PrintWindow returned false; trying CopyFromScreen' } else { Write-Output "PrintWindow ok" }
# check if bitmap is all-zero; fallback to screen copy
$probe = $bmp.GetPixel([int]($w/2), [int]($ht/2))
Write-Output "center pixel: $($probe.R),$($probe.G),$($probe.B)"
if ($ok -and ($probe.R -ne 0 -or $probe.G -ne 0 -or $probe.B -ne 0)) {
  $bmp.Save($Out, [System.Drawing.Imaging.ImageFormat]::Png)
} else {
  $g2 = [System.Drawing.Graphics]::FromImage($bmp); $g2.CopyFromScreen($wr.Left, $wr.Top, 0, 0, (New-Object System.Drawing.Size $w, $ht)); $g2.Dispose(); $bmp.Save($Out, [System.Drawing.Imaging.ImageFormat]::Png)
}
Write-Output "saved $Out ($w x $ht)"
