<#
   Export a .docx to .pdf using the locally installed Word.

   Why: every document shipped to reviewers comes in both Word and PDF form.
   Their machines may not have Office, and they may read on a phone, where PDF
   has the lowest barrier.

   Usage:
       powershell -NoProfile -ExecutionPolicy Bypass -File scripts/docx_to_pdf.ps1 -In "a.docx" -Out "a.pdf"

   Raises if Word is not installed; callers treat that as "skip" (.docx is still
   readable).

   ASCII-only on purpose: Windows PowerShell 5.1 mis-decodes non-ASCII bytes in a
   .ps1 without a BOM, which can break parsing.
#>
param(
    [Parameter(Mandatory = $true)][string]$In,
    [Parameter(Mandatory = $true)][string]$Out
)

$ErrorActionPreference = 'Stop'

$source = (Resolve-Path -LiteralPath $In).Path
$targetDir = Split-Path -Parent $Out
if ($targetDir -and -not (Test-Path -LiteralPath $targetDir)) {
    New-Item -ItemType Directory -Force -Path $targetDir | Out-Null
}
$target = [System.IO.Path]::GetFullPath($Out)

$word = New-Object -ComObject Word.Application
$word.Visible = $false
$word.DisplayAlerts = 0
try {
    # Open read-only, no revisions, no prompts; wdFormatPDF = 17
    $document = $word.Documents.Open($source, $false, $true)
    $document.SaveAs([ref]$target, [ref]17)
    $pages = $document.ComputeStatistics(2)
    $document.Close(0)
    Write-Output "OK pages=$pages $target"
}
finally {
    $word.Quit()
    [System.Runtime.InteropServices.Marshal]::ReleaseComObject($word) | Out-Null
}
