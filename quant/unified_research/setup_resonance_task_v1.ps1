# 注册「共振优选每日刷新」计划任务（每天 13:35 全执行）
# ============================================================
# 本文件在本机用 PowerShell（建议管理员）运行一次即可，之后每天 13:35 自动执行：
#   交易日校验 → 共振优选v2选股落盘 → 0命中清空板块 → 同步平台JSON → git提交推送
# 静默运行：pythonw.exe 无黑窗；日志见 logs/resonance_YYYYMMDD.log
# 交易日保护：周末/节假日自动跳过，不写盘不推送
# 删除任务：Unregister-ScheduledTask -TaskName "共振优选每日刷新" -Confirm:$false
# ============================================================
$ErrorActionPreference = "Stop"

$tn     = "共振优选每日刷新"
$py     = "C:\Users\73873\.workbuddy\binaries\python\envs\default\Scripts\pythonw.exe"
$script = "D:\投研工作台\quant\unified_research\run_resonance_daily_v1.py"
$wd     = "D:\投研工作台\quant\unified_research"

if (-not (Test-Path $script)) {
    Write-Host "[ERROR] Cannot find $script"
    exit 1
}
if (-not (Test-Path $py)) {
    Write-Host "[ERROR] Cannot find $py"
    exit 1
}

# 先删旧版（若已存在），避免重复注册
$old = Get-ScheduledTask -TaskName $tn -ErrorAction SilentlyContinue
if ($old) {
    Unregister-ScheduledTask -TaskName $tn -Confirm:$false
    Write-Host "[清理] 已删除旧版 $tn"
}

$action   = New-ScheduledTaskAction -Execute $py -Argument ('"{0}"' -f $script) -WorkingDirectory $wd
$trigger  = New-ScheduledTaskTrigger -Daily -At "13:35"
$settings = New-ScheduledTaskSettingsSet `
               -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
               -StartWhenAvailable `
               -ExecutionTimeLimit (New-TimeSpan -Hours 2)

Register-ScheduledTask -TaskName $tn `
    -Action $action -Trigger $trigger -Settings $settings -Force

Write-Host "OK 计划任务 $tn 已注册（每天 13:35 静默全执行共振优选）"
Write-Host "    日志目录：$wd\logs\"
