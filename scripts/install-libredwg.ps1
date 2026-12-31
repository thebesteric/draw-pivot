# 为 Windows x64 开发环境安装固定版本的 DWG 转换器，不修改系统 PATH。
$ErrorActionPreference = 'Stop'
$destination = Join-Path $PSScriptRoot '..\libs\libredwg\windows-x64'
$required = @('dwg2dxf.exe', 'dxf2dwg.exe', 'libredwg-0.dll', 'libiconv-2.dll', 'README.txt')
$missing = @($required | Where-Object { -not (Test-Path -LiteralPath (Join-Path $destination $_) -PathType Leaf) })

$url = 'https://github.com/LibreDWG/libredwg/releases/download/0.15/libredwg-0.15-win64.zip'
$sha256 = 'd1470a554df855d6adc6423e6e6dc564ff1ac64506d552c34816ce6b454e23da'
# 常规检出已经包含运行文件，只有缺失时才下载并按白名单补齐。
if ($missing.Count -gt 0) {
    $archive = Join-Path ([System.IO.Path]::GetTempPath()) ("libredwg-" + [Guid]::NewGuid() + ".zip")
    try {
        Invoke-WebRequest -Uri $url -OutFile $archive -UseBasicParsing -TimeoutSec 120
        if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $sha256) {
            throw 'LibreDWG archive digest mismatch.'
        }
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [System.IO.Directory]::CreateDirectory($destination) | Out-Null
        $zip = [System.IO.Compression.ZipFile]::OpenRead($archive)
        try {
            foreach ($name in $missing) {
                $entry = $zip.GetEntry($name)
                if ($null -eq $entry) { throw "Missing LibreDWG archive entry: $name" }
                [System.IO.Compression.ZipFileExtensions]::ExtractToFile($entry, (Join-Path $destination $name), $false)
            }
        } finally {
            $zip.Dispose()
        }
    } finally {
        if (Test-Path -LiteralPath $archive) { Remove-Item -LiteralPath $archive }
    }
}

# 同时验证预览转换器和测试图纸生成器能够加载本地动态库。
foreach ($program in 'dwg2dxf.exe', 'dxf2dwg.exe') {
    & (Join-Path $destination $program) --version
    if ($LASTEXITCODE -ne 0) { throw 'LibreDWG installation check failed.' }
}
