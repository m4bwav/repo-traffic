# 2026-12-04 Workshop item discovery: plain curl got no ids

op: dead-end

`curl -s https://steamcommunity.com/profiles/76561197988198474/myworkshopfiles/?numperpage=30` returned no `filedetails/?id=` matches, so the pre-capture check for unlisted Workshop items found nothing. The cause wasn't checked: it may be a block, a consent page, or a page that needs JS. Next time, try the skill's PowerShell route (Invoke-WebRequest) or ask Mark for new ids. Capture `--window last` and build both worked.
