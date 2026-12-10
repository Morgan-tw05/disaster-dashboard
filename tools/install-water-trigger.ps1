# 在 Windows 工作排程器建立「每 10 分鐘觸發一次 Collect water levels」的工作。
# 要用「系統管理員」身分的 PowerShell 執行，這台電腦的執行原則是 AllSigned，所以要加 -ExecutionPolicy Bypass：
#
#   安裝或更換 token： powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\install-water-trigger.ps1
#   移除：            powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\install-water-trigger.ps1 -Uninstall
#
# 做的事：
#   1. 請你貼上 GitHub token（只能觸發這個 repo 的 Actions，建立方式見 README），先確認 token 能用
#   2. 把 token 和 trigger-water.ps1 放到 C:\ProgramData\disaster-dashboard：
#      只有系統管理員能修改；執行工作的 LOCAL SERVICE 只能讀；一般使用者和 runner（NETWORK SERVICE）都讀不到 token
#   3. 建立排程工作：以 LOCAL SERVICE 身分每 10 分鐘執行一次（不用登入、不會跳出視窗）
#   4. 立刻執行一次，顯示結果
param(
  [switch]$Uninstall,
  [string]$Repo, # 不填就從這個資料夾的 git 設定讀
  [string]$Workflow = 'collect-water.yml',
  [string]$Ref = 'main'
)

$ErrorActionPreference = 'Stop'
$TaskPath = '\disaster-dashboard\'
$TaskName = 'collect-water'
$InstallDir = Join-Path $env:ProgramData 'disaster-dashboard'
$TokenFile = Join-Path $InstallDir 'github-token.txt'
$ScriptFile = Join-Path $InstallDir 'trigger-water.ps1'
$LogFile = Join-Path $InstallDir 'trigger-water.log'

# 內建帳號用 SID 指定，中文版 Windows 的帳號名稱可能被翻譯
$SID_ADMINS = 'S-1-5-32-544'
$SID_SYSTEM = 'S-1-5-18'
$SID_LOCAL_SERVICE = 'S-1-5-19'
$SID_USERS = 'S-1-5-32-545'

function Fail([string]$Message) {
  Write-Host ''
  Write-Host $Message -ForegroundColor Red
  exit 1
}

$me = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
  Fail '請用「系統管理員身分」開啟 PowerShell 再執行（開始 → 搜尋 PowerShell → 右鍵「以系統管理員身分執行」）。'
}

# ---- 移除 ----
if ($Uninstall) {
  if (Get-ScheduledTask -TaskPath $TaskPath -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskPath $TaskPath -TaskName $TaskName -Confirm:$false
    Write-Host '已刪除排程工作。'
  }
  if (Test-Path $InstallDir) {
    Remove-Item $InstallDir -Recurse -Force
    Write-Host "已刪除 $InstallDir（含 token）。"
  }
  Write-Host '記得到 GitHub 的 Settings → Developer settings → Fine-grained tokens 把這個 token 刪掉。' -ForegroundColor Yellow
  exit 0
}

# ---- 找出 repo ----
if (-not $Repo) {
  $gitConfig = Join-Path $PSScriptRoot '..\.git\config'
  if (Test-Path $gitConfig) {
    $m = [regex]::Match((Get-Content $gitConfig -Raw), 'github\.com[:/]+([\w.-]+)/([\w.-]+?)(?:\.git)?\s*(?:\r?\n|$)')
    if ($m.Success) { $Repo = "$($m.Groups[1].Value)/$($m.Groups[2].Value)" }
  }
  if (-not $Repo) { Fail '找不到 GitHub repo，請用 -Repo 指定，例如 -Repo Morgan-tw05/disaster-dashboard' }
}
$source = Join-Path $PSScriptRoot 'trigger-water.ps1'
if (-not (Test-Path $source)) { Fail "找不到 $source" }

Write-Host "repo：$Repo"
Write-Host "workflow：$Workflow（分支 $Ref）"
Write-Host ''

# ---- 讀 token，先確認能用 ----
Write-Host '請貼上 GitHub 的 fine-grained token（以 github_pat_ 開頭；輸入時只會顯示 *，貼上後按 Enter）'
$secure = Read-Host 'token' -AsSecureString
$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try { $token = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr).Trim() }
finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }

if (-not $token) { Fail '沒有輸入 token。' }
if ($token.StartsWith('ghp_')) {
  Fail '這是 classic token，權限範圍太大，不要存在電腦上。請改建 fine-grained token（README 有步驟），再到 GitHub 把這個 classic token 刪掉。'
}
if (-not $token.StartsWith('github_pat_')) { Fail '這看起來不是 GitHub 的 fine-grained token（應該以 github_pat_ 開頭），請重新複製。' }

[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$headers = @{
  Authorization          = "Bearer $token"
  Accept                 = 'application/vnd.github+json'
  'X-GitHub-Api-Version' = '2022-11-28'
}
try {
  $wf = Invoke-RestMethod -Uri "https://api.github.com/repos/$Repo/actions/workflows/$Workflow" -Headers $headers `
    -UserAgent 'disaster-dashboard-water-trigger' -TimeoutSec 30 -UseBasicParsing
} catch {
  $err = $_ # switch 裡面的 $_ 會變成 switch 的值，先存起來
  $status = if ($err.Exception.Response) { [int]$err.Exception.Response.StatusCode } else { $null }
  switch ($status) {
    401 { Fail 'token 無效：可能複製不完整、已過期或已被刪除。' }
    { $_ -in 403, 404 } { Fail "token 看不到 $Repo 的 Actions：Repository access 要選這個 repo，Repository permissions 的 Actions 要設成 Read and write。" }
    default { Fail "連不上 GitHub：$($err.Exception.Message)" }
  }
}
Write-Host "token 可以讀取 workflow「$($wf.name)」。" -ForegroundColor Green

# ---- 放檔案、設定權限 ----
New-Item -ItemType Directory -Force $InstallDir | Out-Null
# 不繼承 ProgramData 的權限（預設一般使用者可以在裡面建檔案）：
#   系統管理員、SYSTEM 完整權限；LOCAL SERVICE 讀取、執行；一般使用者只能看到資料夾裡有哪些檔案（不含子檔案的讀取權）
& icacls.exe $InstallDir /inheritance:r /grant:r "*${SID_ADMINS}:(OI)(CI)F" "*${SID_SYSTEM}:(OI)(CI)F" "*${SID_LOCAL_SERVICE}:(OI)(CI)RX" "*${SID_USERS}:(RX)" | Out-Null
if ($LASTEXITCODE -ne 0) { Fail "設定 $InstallDir 的權限失敗。" }

[IO.File]::WriteAllText($TokenFile, $token)
$token = $null
Copy-Item $source $ScriptFile -Force
if (-not (Test-Path $LogFile)) { New-Item -ItemType File $LogFile | Out-Null }
# 紀錄檔：LOCAL SERVICE 要能寫，一般使用者可以讀（方便查看，裡面沒有 token）
& icacls.exe $LogFile /grant "*${SID_LOCAL_SERVICE}:(M)" "*${SID_USERS}:(R)" | Out-Null
if (Test-Path "$LogFile.old") { & icacls.exe "$LogFile.old" /grant "*${SID_USERS}:(R)" | Out-Null }
Write-Host "token 和腳本已放到 $InstallDir"

# ---- 建立排程工作 ----
$powershell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$arguments = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$ScriptFile`" -Repo $Repo -Workflow $Workflow -Ref $Ref"
$action = New-ScheduledTaskAction -Execute $powershell -Argument $arguments

# 每小時的 3、13、23…分執行（跟原本 GitHub 排程的時間一樣，避開整點）；不設結束時間 = 一直重複
$now = Get-Date
$start = $now.Date.AddHours($now.Hour).AddMinutes([math]::Floor($now.Minute / 10) * 10 + 3)
if ($start -le $now.AddSeconds(30)) { $start = $start.AddMinutes(10) }
$trigger = New-ScheduledTaskTrigger -Once -At $start -RepetitionInterval (New-TimeSpan -Minutes 10)

$account = (New-Object Security.Principal.SecurityIdentifier $SID_LOCAL_SERVICE).Translate([Security.Principal.NTAccount]).Value
$principal = New-ScheduledTaskPrincipal -UserId $account -LogonType ServiceAccount -RunLevel Limited

# 錯過時間（睡眠、關機）就在開機後補跑一次；用電池也要跑；沒網路就不跑；最多跑 2 分鐘；上一次還沒結束就跳過
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
  -RunOnlyIfNetworkAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 2) -MultipleInstances IgnoreNew

Register-ScheduledTask -TaskPath $TaskPath -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal `
  -Settings $settings -Description "每 10 分鐘請 GitHub 執行 $Repo 的 $Workflow（抓水利署水位）。由 tools\install-water-trigger.ps1 建立。" `
  -Force | Out-Null
Write-Host "已建立排程工作：工作排程器 → 工作排程器程式庫 → disaster-dashboard → $TaskName（以 $account 執行）"

# ---- 立刻跑一次 ----
Write-Host ''
Write-Host '測試：現在執行一次…'
$before = (Get-Item $LogFile).Length
Start-ScheduledTask -TaskPath $TaskPath -TaskName $TaskName
$deadline = (Get-Date).AddSeconds(60)
do {
  Start-Sleep -Seconds 2
  $state = (Get-ScheduledTask -TaskPath $TaskPath -TaskName $TaskName).State
} while ($state -eq 'Running' -and (Get-Date) -lt $deadline)
Start-Sleep -Seconds 1

$last = if ((Get-Item $LogFile).Length -gt $before) { (Get-Content $LogFile -Encoding UTF8 -Tail 1) } else { $null }
$info = Get-ScheduledTaskInfo -TaskPath $TaskPath -TaskName $TaskName
Write-Host ''
if ($last -match '^\S+ \S+ OK') {
  Write-Host "成功：$last" -ForegroundColor Green
  Write-Host "到 GitHub repo 的 Actions → Collect water levels，應該多了一筆剛剛的執行。"
} elseif ($last) {
  Write-Host "失敗：$last" -ForegroundColor Red
  Write-Host '照上面的原因修正後，重新執行這個安裝腳本即可（會覆蓋原本的設定）。'
} else {
  Write-Host "沒有產生紀錄（工作結果代碼 $($info.LastTaskResult)），請打開工作排程器查看這個工作的「歷程記錄」。" -ForegroundColor Red
}
Write-Host ''
Write-Host "下次執行時間：$($info.NextRunTime)"
Write-Host "查看紀錄：Get-Content '$LogFile' -Encoding UTF8 -Tail 20"
