$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$root = Split-Path $PSScriptRoot -Parent
$folder = Join-Path $root 'ui-ts/build'
New-Item -ItemType Directory -Force -Path $folder | Out-Null
$logo = [Drawing.Bitmap]::new((Join-Path $root 'ui-ts/assets/HelixSeed.png'))
$sizes = 16,20,24,32,40,48,64,96,128,256
$buffer = [IO.MemoryStream]::new()
$writer = [IO.BinaryWriter]::new($buffer)
try {
    $writer.Write([int16]0)
    $writer.Write([int16]1)
    $writer.Write([int16]$sizes.Count)
    $offset = 6 + 16 * $sizes.Count
    foreach ($side in $sizes) {
        $bitmap = [Drawing.Bitmap]::new($side,$side)
        $canvas = [Drawing.Graphics]::FromImage($bitmap)
        try {
            $canvas.InterpolationMode = [Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
            $canvas.PixelOffsetMode = [Drawing.Drawing2D.PixelOffsetMode]::HighQuality
            $canvas.DrawImage($logo,0,0,$side,$side)
            $maskStride = 4 * [int][Math]::Ceiling($side / 32)
            $mask = [byte[]]::new($maskStride * $side)
            $length = 40 + $side * $side * 4 + $mask.Length
            $buffer.Position = 6 + 16 * $sizes.IndexOf($side)
            $writer.Write([byte]($side % 256))
            $writer.Write([byte]($side % 256))
            $writer.Write([int16]0)
            $writer.Write([int16]1)
            $writer.Write([int16]32)
            $writer.Write([int]$length)
            $writer.Write([int]$offset)
            $buffer.Position = $offset
            # Win32 BGRA icon with a bottom-up color bitmap and a 1-bit AND mask.
            $writer.Write([int]40)
            $writer.Write([int]$side)
            $writer.Write([int]($side * 2))
            $writer.Write([int16]1)
            $writer.Write([int16]32)
            $writer.Write([byte[]]::new(24))
            for ($row=0; $row -lt $side; $row++) {
                for ($x=0; $x -lt $side; $x++) {
                    $pixel = $bitmap.GetPixel($x, $side-1-$row)
                    $writer.Write($pixel.ToArgb())
                    if ($pixel.A -eq 0) {
                        $index = $row * $maskStride + ($x -shr 3)
                        $mask[$index] = $mask[$index] -bor (128 -shr ($x % 8))
                    }
                }
            }
            $writer.Write($mask)
            $offset += $length
        } finally {
            $canvas.Dispose()
            $bitmap.Dispose()
        }
    }
    [IO.File]::WriteAllBytes((Join-Path $folder 'icon.ico'),$buffer.ToArray())
} finally {
    $writer.Dispose()
    $logo.Dispose()
}
