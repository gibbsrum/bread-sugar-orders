Add-Type -AssemblyName System.Speech
$speaker = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
    while ($null -ne ($line = [Console]::ReadLine())) {
        try {
            $message = $line | ConvertFrom-Json
            $speaker.SpeakAsyncCancelAll()
            if ($message.text) {
                $speaker.Rate = [Math]::Max(-10, [Math]::Min(10, [int]$message.rate))
                $speaker.Volume = [Math]::Max(0, [Math]::Min(100, [int]$message.volume))
                [void]$speaker.SpeakAsync([string]$message.text)
            }
        } catch { }
    }
} finally {
    $speaker.SpeakAsyncCancelAll()
    $speaker.Dispose()
}
