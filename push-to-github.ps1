# push-to-github.ps1
Write-Host "推送代码到 GitHub" -ForegroundColor Green
Write-Host "=================" -ForegroundColor Green
Write-Host ""

# 检查是否已经初始化 Git
if (-not (Test-Path ".git")) {
    Write-Host "初始化 Git 仓库..." -ForegroundColor Yellow
    git init
    
    # 创建 .gitignore
    Write-Host "创建 .gitignore..." -ForegroundColor Yellow
    @"
__pycache__/
*.pyc
*.pyo
*.pyd
venv/
env/
ENV/
build/
dist/
*.spec
*.exe
*.log
.vscode/
.idea/
"@ | Out-File -FilePath .gitignore -Encoding utf8
    
    Write-Host "添加文件到 Git..." -ForegroundColor Yellow
    git add .
    
    Write-Host "提交到本地仓库..." -ForegroundColor Yellow
    git commit -m "初始提交：机械臂备份工具 v1.0"
} else {
    Write-Host "Git 仓库已存在，检查是否有修改..." -ForegroundColor Yellow
    $status = git status --porcelain
    if ($status) {
        Write-Host "发现修改，正在提交..." -ForegroundColor Yellow
        git add .
        git commit -m "更新：$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
    } else {
        Write-Host "没有需要提交的修改" -ForegroundColor Green
    }
}

# 检查是否已添加远程仓库
$remotes = git remote
if ($remotes -notcontains "origin") {
    Write-Host "添加远程仓库..." -ForegroundColor Yellow
    git remote add origin https://github.com/Yccj/RobotTool.git
}

# 推送
Write-Host ""
Write-Host "推送到 GitHub..." -ForegroundColor Yellow
git branch -M main
git push -u origin main

if ($LASTEXITCODE -eq 0) {
    Write-Host ""
    Write-Host "✓ 推送成功！" -ForegroundColor Green
    Write-Host "仓库地址：https://github.com/Yccj/RobotTool" -ForegroundColor Cyan
} else {
    Write-Host ""
    Write-Host "✗ 推送失败！" -ForegroundColor Red
    Write-Host ""
    Write-Host "可能的原因："
    Write-Host "1. 需要身份验证 - 请使用 Personal Access Token"
    Write-Host "2. 远程仓库已有内容但本地没有 - 尝试先执行：git pull origin main --allow-unrelated-histories"
    Write-Host "3. 网络问题 - 检查网络连接"
}

Read-Host "`n按Enter键退出"