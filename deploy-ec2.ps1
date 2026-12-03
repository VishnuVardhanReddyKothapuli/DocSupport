param(
    [Parameter(Mandatory = $true)]
    [string]$Ec2Ip,
    [string]$KeyPath = "$HOME\Downloads\docsupport-key.pem",
    [string]$User = "ubuntu"
)

$ErrorActionPreference = "Stop"

$sshExe = if (Test-Path "C:\Windows\System32\OpenSSH\ssh.exe") { "C:\Windows\System32\OpenSSH\ssh.exe" } else { "ssh" }
$scpExe = if (Test-Path "C:\Windows\System32\OpenSSH\scp.exe") { "C:\Windows\System32\OpenSSH\scp.exe" } else { "scp" }

if (-not (Test-Path $KeyPath)) {
    throw "Key file not found at: $KeyPath. Pass -KeyPath 'C:\path\to\your-key.pem'."
}
if (-not (Test-Path ".env")) {
    throw ".env file not found in current directory. Copy .env.example to .env and add your keys first."
}

$archive = Join-Path $env:TEMP "docsupport-deploy.tar.gz"
if (Test-Path $archive) { Remove-Item $archive -Force }

Write-Host "1. Packaging project files..." -ForegroundColor Cyan
tar --exclude="node_modules" --exclude=".git" --exclude="__pycache__" --exclude=".venv" --exclude="venv" --exclude="dist" -czf $archive .

Write-Host "2. Uploading project & .env to EC2 ($Ec2Ip)..." -ForegroundColor Cyan
& $sshExe -i $KeyPath -o StrictHostKeyChecking=accept-new "$User@$Ec2Ip" "mkdir -p ~/docsupport"
& $scpExe -i $KeyPath $archive "$User@$Ec2Ip`:~/docsupport/deploy.tar.gz"
& $scpExe -i $KeyPath ".env" "$User@$Ec2Ip`:~/docsupport/.env"
Remove-Item $archive -Force

Write-Host "3. Setting up swap, Docker, and starting DocSupport on EC2..." -ForegroundColor Cyan
$remoteScript = @'
set -e
cd ~/docsupport
tar -xzf deploy.tar.gz && rm -f deploy.tar.gz

# Ensure Vite uses same-origin Nginx proxy (/api) and disable Celery for Free Tier RAM
sed -i 's|^VITE_API_URL=.*|VITE_API_URL=|' .env
grep -q '^VITE_API_URL=' .env || echo 'VITE_API_URL=' >> .env
sed -i 's|^USE_CELERY=.*|USE_CELERY=false|' .env
grep -q '^USE_CELERY=' .env || echo 'USE_CELERY=false' >> .env

# Add 4 GB swap if not present (prevents OOM on 1 GB Free Tier EC2)
if [ ! -f /swapfile ]; then
    echo "Creating 4 GB swapfile..."
    sudo fallocate -l 4G /swapfile
    sudo chmod 600 /swapfile
    sudo mkswap /swapfile
    sudo swapon /swapfile
    echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
fi

# Install Docker & Compose plugin if missing
if ! command -v docker >/dev/null 2>&1; then
    echo "Installing Docker..."
    sudo apt-get update
    sudo apt-get install -y ca-certificates curl gnupg
    sudo install -m 0755 -d /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
    sudo chmod a+r /etc/apt/keyrings/docker.gpg
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
    sudo apt-get update
    sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
    sudo usermod -aG docker ubuntu
fi

echo "Building and starting containers..."
sudo docker compose up -d --build
sudo docker compose ps
'@

$remoteScript -replace "`r`n", "`n" | & $sshExe -i $KeyPath "$User@$Ec2Ip" "bash -s"

Write-Host "`nDeployment complete!" -ForegroundColor Green
Write-Host "Open in browser: http://$Ec2Ip" -ForegroundColor Green
Write-Host "API Docs:        http://$Ec2Ip/docs" -ForegroundColor Green
