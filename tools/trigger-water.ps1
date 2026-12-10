# 請 GitHub 執行一次 Collect water levels（collect-water.yml），由 Windows 工作排程器每 10 分鐘呼叫。
# GitHub 的排程常延遲、漏跑，甚至完全不觸發，所以改由台灣這台電腦自己定時觸發。
# 不要直接放在 repo 裡執行：用 install-water-trigger.ps1 安裝，它會把這個檔案和 token 放到只有系統管理員能改的資料夾。
param(
  [Parameter(Mandatory = $true)][string]$Repo, # 例如 Morgan-tw05/disaster-dashboard
  [string]$Workflow = 'collect-water.yml',
  [string]$Ref = 'main'
)

$ErrorActionPreference = 'Stop'
$TokenFile = Join-Path $PSScriptRoot 'github-token.txt'
$LogFile = Join-Path $PSScriptRoot 'trigger-water.log'
$LogMaxBytes = 1MB # 大約半年的紀錄；超過就改名成 .old，只留一份舊的

function Write-Log([string]$Message) {
  if ((Test-Path $LogFile) -and (Get-Item $LogFile).Length -gt $LogMaxBytes) {
    Move-Item $LogFile "$LogFile.old" -Force
  }
  Add-Content -Path $LogFile -Value ('{0:yyyy-MM-dd HH:mm:ss} {1}' -f (Get-Date), $Message) -Encoding UTF8
}

# GitHub 回傳的錯誤碼 → 可能的原因
$Reasons = @{
  401 = 'token 錯誤、過期或已被刪除，請重新產生 token 再執行 install-water-trigger.ps1'
  403 = 'token 權限不足：Repository permissions 的 Actions 要設成 Read and write'
  404 = '找不到 repo 或 workflow：token 的 Repository access 要包含這個 repo'
  422 = 'workflow 沒有 workflow_dispatch，或分支不存在'
}

try {
  [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
  $token = (Get-Content $TokenFile -Raw).Trim()
  $params = @{
    Method          = 'Post'
    Uri             = "https://api.github.com/repos/$Repo/actions/workflows/$Workflow/dispatches"
    Headers         = @{
      Authorization          = "Bearer $token"
      Accept                 = 'application/vnd.github+json'
      'X-GitHub-Api-Version' = '2022-11-28'
    }
    Body            = (@{ ref = $Ref } | ConvertTo-Json -Compress)
    ContentType     = 'application/json'
    UserAgent       = 'disaster-dashboard-water-trigger'
    TimeoutSec      = 30
    UseBasicParsing = $true
  }
  Invoke-RestMethod @params | Out-Null
  Write-Log "OK 已觸發 $Workflow（$Ref）"
} catch {
  $status = $null
  if ($_.Exception.Response) { $status = [int]$_.Exception.Response.StatusCode }
  $detail = if ($_.ErrorDetails.Message) { $_.ErrorDetails.Message } else { $_.Exception.Message }
  $reason = if ($status -and $Reasons.ContainsKey($status)) { $Reasons[$status] } else { '網路問題或 GitHub 暫時故障，下次會再試' }
  Write-Log "FAIL $status $reason｜$($detail -replace '\s+', ' ')"
  exit 1
}
