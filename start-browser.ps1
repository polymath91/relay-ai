$chrome = @("$env:ProgramFiles\Google\Chrome\Application\chrome.exe", "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe", "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $chrome) { throw 'Chrome not found.' }
& $chrome '--remote-debugging-port=9222' '--remote-debugging-address=127.0.0.1' "--user-data-dir=$env:LOCALAPPDATA\RelayAIChrome" 'https://gemini.google.com/'
