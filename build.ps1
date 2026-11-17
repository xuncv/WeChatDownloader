param(
    [string]$AardioExe='D:\Program Files (x86)\aardio\aardio.exe',
    [string]$Project=$PSScriptRoot
)
$ErrorActionPreference='Stop'
$Project=(Resolve-Path -LiteralPath $Project).Path
[xml]$definition=Get-Content -LiteralPath (Join-Path $Project 'default.aproj') -Raw
$output=Join-Path (Join-Path $Project 'dist') $definition.project.output
if(-not (Test-Path -LiteralPath $AardioExe)){throw '请指定 aardio.exe 路径'}
Add-Type @'
using System;
using System.Text;
using System.Runtime.InteropServices;
public static class PureAardioBuildWindows {
 public delegate bool EnumCallback(IntPtr h,IntPtr l);
 [DllImport("user32.dll")] public static extern bool EnumWindows(EnumCallback f,IntPtr l);
 [DllImport("user32.dll")] public static extern bool EnumChildWindows(IntPtr h,EnumCallback f,IntPtr l);
 [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h,out uint p);
 [DllImport("user32.dll",CharSet=CharSet.Unicode)] public static extern int GetWindowText(IntPtr h,StringBuilder s,int n);
 [DllImport("user32.dll",CharSet=CharSet.Unicode)] public static extern int GetClassName(IntPtr h,StringBuilder s,int n);
 [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h,uint m,IntPtr w,IntPtr l);
 [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h,int c);
 public static string Text(IntPtr h){var s=new StringBuilder(4096);GetWindowText(h,s,s.Capacity);return s.ToString();}
 public static string Class(IntPtr h){var s=new StringBuilder(256);GetClassName(h,s,s.Capacity);return s.ToString();}
 public static IntPtr FindIde(uint pid){IntPtr found=IntPtr.Zero;EnumWindows((h,l)=>{uint p;GetWindowThreadProcessId(h,out p);if(p==pid&&Class(h).StartsWith("Afx:")){found=h;return false;}return true;},IntPtr.Zero);return found;}
 public static string ErrorDialog(uint pid){string result="";EnumWindows((h,l)=>{uint p;GetWindowThreadProcessId(h,out p);if(p==pid&&Class(h)=="#32770"){EnumChildWindows(h,(c,x)=>{if(Class(c)=="Static"){string t=Text(c);if(t.Contains("错误")||t.Contains("Error")||t.Contains("Expected"))result+=t;}return true;},IntPtr.Zero);}return true;},IntPtr.Zero);return result;}
}
'@
$before=[datetime]::UtcNow
$ideProcess=Start-Process -FilePath $AardioExe -ArgumentList ('"'+(Join-Path $Project 'default.aproj')+'"') -PassThru
$ideHandle=[IntPtr]::Zero
try {
 $limit=(Get-Date).AddSeconds(25)
 while((Get-Date)-lt $limit){
  $ideHandle=[PureAardioBuildWindows]::FindIde([uint32]$ideProcess.Id)
  if($ideHandle-ne [IntPtr]::Zero){break}
  Start-Sleep -Milliseconds 150
 }
 if($ideHandle-eq [IntPtr]::Zero){throw '未找到本次启动的 IDE'}
 [PureAardioBuildWindows]::ShowWindow($ideHandle,0)|Out-Null
 Start-Sleep -Milliseconds 700
 [PureAardioBuildWindows]::PostMessage($ideHandle,0x111,[IntPtr]0x8317,[IntPtr]::Zero)|Out-Null
 $limit=(Get-Date).AddSeconds(45)
 $built=$false
 while((Get-Date)-lt $limit){
  if(Test-Path -LiteralPath $output){
   $file=Get-Item -LiteralPath $output
   if($file.Length-gt 0-and $file.LastWriteTimeUtc-gt $before){$built=$true;break}
  }
  $diagnostic=[PureAardioBuildWindows]::ErrorDialog([uint32]$ideProcess.Id)
  if($diagnostic){throw $diagnostic}
  Start-Sleep -Milliseconds 200
 }
 if(-not $built){throw '等待编译结果超时'}
} finally {
 if($ideHandle-ne [IntPtr]::Zero){[PureAardioBuildWindows]::PostMessage($ideHandle,0x10,[IntPtr]::Zero,[IntPtr]::Zero)|Out-Null}
 if(-not $ideProcess.WaitForExit(2000)){Stop-Process -Id $ideProcess.Id -Force}
}
Write-Output "已生成：$output"
