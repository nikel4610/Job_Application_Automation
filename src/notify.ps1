param([string]$Report, [int]$Count, [int]$Issues)
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml('<toast><visual><binding template="ToastGeneric"><text></text><text></text></binding></visual></toast>')
$nodes = $xml.GetElementsByTagName('text')
$nodes.Item(0).InnerText = "채용공고 추천 $Count 건 · 확인 필요 $Issues 건"
$nodes.Item(1).InnerText = $Report
$toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
$toast.Tag = [IO.Path]::GetFileNameWithoutExtension($Report)
$toast.Group = 'JobReport'
$notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('Microsoft.Windows.PowerShell')
$notifier.Show($toast)
