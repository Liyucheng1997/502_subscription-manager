"""生成 catalog.json（订阅服务目录）和 icons/brands/*.svg（品牌图标磁贴）。

图标来自 simple-icons（CC0）、@iconify-json/logos（CC0）和 @lobehub/icons-static-svg（MIT）。用法：
    npm pack simple-icons@13 @iconify-json/logos @lobehub/icons-static-svg   # 分别解压
    python tools/build_catalog.py <simple-icons/icons> <logos/icons.json> <lobehub/icons>
"""
import json
from pathlib import Path
import re
import sys

M, Y, W = 'month', 'year', 'week'
# key: (名称, 分类, 颜色, 图标, 发件域名, 关键词, 管理页, 套餐[(名称, 金额, 币种, 周期)], 标记)
# 关键词按整词匹配；标记 multi=同一商家会有多笔独立订阅（域名、主机），usage=按量计费
S = {
    # AI
    'claude': ('Claude', 'ai', '#d97757', 'claude', ['anthropic.com', 'claude.ai', 'claude.com'], ['claude', 'anthropic', 'claude.ai'], 'https://claude.ai/settings/billing', [('Pro', 20, 'USD', M), ('Max 5x', 100, 'USD', M), ('Max 20x', 200, 'USD', M), ('Pro 年付', 200, 'USD', Y)]),
    'openai': ('ChatGPT / Codex', 'ai', '#0d0d0d', 'openai', ['openai.com', 'chatgpt.com'], ['chatgpt', 'openai', 'codex'], 'https://chatgpt.com/#settings/Subscription', [('Plus', 20, 'USD', M), ('Pro', 200, 'USD', M)]),
    'google-ai': ('Google AI / Gemini', 'ai', '#1c69ff', 'googlegemini', [], ['google ai pro', 'google ai ultra', 'google ai plus', 'gemini advanced', 'gemini'], 'https://one.google.com/settings', [('AI Pro', 19.99, 'USD', M)]),
    'cursor': ('Cursor', 'ai', '#1d1d1f', '', ['cursor.com', 'cursor.sh', 'anysphere.co'], ['cursor', 'anysphere', 'cursor ai'], 'https://cursor.com/dashboard', [('Pro', 20, 'USD', M)]),
    'copilot': ('GitHub Copilot', 'ai', '#24292f', 'githubcopilot', [], ['github copilot', 'copilot pro'], 'https://github.com/settings/billing', [('Pro', 10, 'USD', M), ('Pro+', 39, 'USD', M)]),
    'perplexity': ('Perplexity', 'ai', '#1f7a85', 'perplexity', ['perplexity.ai'], ['perplexity'], 'https://www.perplexity.ai/settings/account', [('Pro', 20, 'USD', M)]),
    'midjourney': ('Midjourney', 'ai', '#2f3b52', '', ['midjourney.com'], ['midjourney'], 'https://www.midjourney.com/account', [('Basic', 10, 'USD', M), ('Standard', 30, 'USD', M)]),
    'windsurf': ('Windsurf', 'ai', '#0b7a6b', 'codeium', ['codeium.com', 'windsurf.com'], ['windsurf', 'codeium', 'exafunction'], 'https://windsurf.com/subscription/manage-plan', []),
    'suno': ('Suno', 'ai', '#1d1d1f', 'suno', ['suno.com', 'suno.ai'], ['suno'], 'https://suno.com/account', []),
    'elevenlabs': ('ElevenLabs', 'ai', '#1d1d1f', 'elevenlabs', ['elevenlabs.io'], ['elevenlabs', 'eleven labs'], 'https://elevenlabs.io/app/subscription', []),
    'runway': ('Runway', 'ai', '#1d1d1f', '', ['runwayml.com'], ['runway', 'runwayml'], 'https://app.runwayml.com/', []),
    'grok': ('Grok / xAI', 'ai', '#1d1d1f', '', ['x.ai'], ['supergrok', 'grok', 'xai llc'], 'https://grok.com/', []),
    'openrouter': ('OpenRouter', 'ai', '#5460e6', '', ['openrouter.ai'], ['openrouter'], 'https://openrouter.ai/settings/credits', [], 'usage'),
    'kimi': ('Kimi', 'ai', '#16191e', '', ['moonshot.cn', 'kimi.com', 'moonshot.ai'], ['kimi', '月之暗面', 'moonshot'], 'https://www.kimi.com/', []),
    'zhipu': ('智谱 GLM', 'ai', '#3859ff', '', ['bigmodel.cn', 'z.ai', 'zhipuai.cn'], ['智谱', 'bigmodel', 'glm coding', 'zhipu'], 'https://bigmodel.cn/', []),
    'minimax': ('MiniMax', 'ai', '#e1435a', '', ['minimax.io', 'minimaxi.com'], ['minimax'], 'https://www.minimax.io/', []),
    'deepl': ('DeepL', 'ai', '#0f2b46', 'deepl', ['deepl.com'], ['deepl'], 'https://www.deepl.com/account', []),
    'manus': ('Manus', 'ai', '#34322d', '', ['manus.im'], ['manus'], 'https://manus.im/', []),
    'lovable': ('Lovable', 'ai', '#e0457b', '', ['lovable.dev'], ['lovable'], 'https://lovable.dev/settings', []),
    # 开发与云
    'github': ('GitHub', 'dev', '#24292f', 'github', ['github.com'], ['github'], 'https://github.com/settings/billing', [('Pro', 4, 'USD', M)]),
    'vercel': ('Vercel', 'dev', '#1d1d1f', 'vercel', ['vercel.com'], ['vercel'], 'https://vercel.com/dashboard', [('Pro', 20, 'USD', M)]),
    'cloudflare': ('Cloudflare', 'dev', '#d9680f', 'cloudflare', ['cloudflare.com'], ['cloudflare'], 'https://dash.cloudflare.com/', [], 'multi'),
    'ovh': ('OVHcloud', 'dev', '#123f6d', 'ovh', ['ovh.com', 'ovh.net', 'ovhcloud.com', 'ovh.it', 'ovh.ie'], ['ovh', 'ovhcloud', 'ovh srl', 'ovh sas'], 'https://www.ovh.com/manager/', [], 'multi'),
    'aws': ('AWS', 'dev', '#232f3e', 'amazonwebservices', ['aws.amazon.com', 'amazonaws.com'], ['amazon web services', 'aws', 'aws emea'], 'https://console.aws.amazon.com/billing/', [], 'usage'),
    'googlecloud': ('Google Cloud', 'dev', '#3367d6', 'googlecloud', [], ['google cloud', 'google cloud platform'], 'https://console.cloud.google.com/billing', [], 'usage'),
    'digitalocean': ('DigitalOcean', 'dev', '#0069ff', 'digitalocean', ['digitalocean.com'], ['digitalocean'], 'https://cloud.digitalocean.com/account/billing', [], 'usage'),
    'hetzner': ('Hetzner', 'dev', '#d50c2d', 'hetzner', ['hetzner.com', 'hetzner.de'], ['hetzner'], 'https://accounts.hetzner.com/', [], 'usage'),
    'aliyun': ('阿里云', 'dev', '#e0590b', 'alibabacloud', ['aliyun.com', 'alibabacloud.com'], ['阿里云', 'aliyun', 'alibaba cloud'], 'https://usercenter2.aliyun.com/', [], 'multi'),
    'tencentcloud': ('腾讯云', 'dev', '#006eff', '', ['cloud.tencent.com', 'tencentcloud.com'], ['腾讯云', 'tencent cloud'], 'https://console.cloud.tencent.com/expense', [], 'multi'),
    'jetbrains': ('JetBrains', 'dev', '#1d1d1f', 'jetbrains', ['jetbrains.com'], ['jetbrains'], 'https://account.jetbrains.com/licenses', []),
    'netlify': ('Netlify', 'dev', '#0b7f79', 'netlify', ['netlify.com'], ['netlify'], 'https://app.netlify.com/', []),
    'supabase': ('Supabase', 'dev', '#1f8a5b', 'supabase', ['supabase.com', 'supabase.io'], ['supabase'], 'https://supabase.com/dashboard', [('Pro', 25, 'USD', M)]),
    'railway': ('Railway', 'dev', '#0b0d0e', 'railway', ['railway.app', 'railway.com'], ['railway corp', 'railway.app'], 'https://railway.com/account/billing', [], 'usage'),
    'replit': ('Replit', 'dev', '#d94a06', 'replit', ['replit.com'], ['replit'], 'https://replit.com/account', []),
    'namecheap': ('Namecheap', 'dev', '#d4501a', 'namecheap', ['namecheap.com'], ['namecheap', 'name-cheap', 'name-cheap.com'], 'https://ap.www.namecheap.com/', [], 'multi'),
    'godaddy': ('GoDaddy', 'dev', '#0f7f80', 'godaddy', ['godaddy.com'], ['godaddy'], 'https://account.godaddy.com/subscriptions', [], 'multi'),
    'porkbun': ('Porkbun', 'dev', '#d9606a', 'porkbun', ['porkbun.com'], ['porkbun'], 'https://porkbun.com/account/domainsSpeedy', [], 'multi'),
    'huggingface': ('Hugging Face', 'dev', '#b57f00', 'huggingface', ['huggingface.co'], ['hugging face', 'huggingface'], 'https://huggingface.co/settings/billing', [('Pro', 9, 'USD', M)]),
    'tailscale': ('Tailscale', 'dev', '#242424', 'tailscale', ['tailscale.com'], ['tailscale'], 'https://login.tailscale.com/admin/settings/billing', []),
    'appledev': ('Apple 开发者计划', 'dev', '#1d1d1f', 'apple', [], ['apple developer program', 'apple developer'], 'https://developer.apple.com/account', [('个人', 99, 'USD', Y)]),
    # 效率与软件
    'microsoft365': ('Microsoft 365', 'work', '#c43e1c', '', ['microsoft.com'], ['microsoft 365', 'office 365', 'microsoft copilot'], 'https://account.microsoft.com/services', []),
    'googleone': ('Google One', 'work', '#3367d6', 'google', [], ['google one'], 'https://one.google.com/settings', []),
    'workspace': ('Google Workspace', 'work', '#3367d6', 'google', [], ['google workspace', 'gsuite', 'g suite'], 'https://admin.google.com/ac/billing', []),
    'icloud': ('iCloud+', 'work', '#2f7fd6', 'icloud', [], ['icloud+', 'icloud'], 'https://support.apple.com/billing', []),
    'notion': ('Notion', 'work', '#1d1d1f', 'notion', ['notion.so', 'makenotion.com', 'notion.com'], ['notion', 'notion labs'], 'https://www.notion.so/my-account', []),
    'figma': ('Figma', 'work', '#d9441a', 'figma', ['figma.com'], ['figma'], 'https://www.figma.com/settings', []),
    'adobe': ('Adobe', 'work', '#d41307', 'adobe', ['adobe.com'], ['adobe', 'creative cloud', 'adobe systems'], 'https://account.adobe.com/plans', []),
    'canva': ('Canva', 'work', '#0095a0', 'canva', ['canva.com'], ['canva', '可画'], 'https://www.canva.com/settings/billing', []),
    '1password': ('1Password', 'work', '#1a6cd4', '1password', ['1password.com', '1password.eu', 'agilebits.com'], ['1password', 'agilebits'], 'https://my.1password.com/billing', []),
    'bitwarden': ('Bitwarden', 'work', '#175ddc', 'bitwarden', ['bitwarden.com'], ['bitwarden'], 'https://vault.bitwarden.com/#/settings/subscription', []),
    'dropbox': ('Dropbox', 'work', '#0061ff', 'dropbox', ['dropbox.com', 'dropboxmail.com'], ['dropbox'], 'https://www.dropbox.com/account/plan', []),
    'obsidian': ('Obsidian', 'work', '#6c4bd6', 'obsidian', ['obsidian.md'], ['obsidian'], 'https://obsidian.md/account', []),
    'zotero': ('Zotero 存储', 'work', '#b3222b', 'zotero', ['zotero.org'], ['zotero', 'digital scholar'], 'https://www.zotero.org/settings/storage', []),
    'overleaf': ('Overleaf', 'work', '#3a7d2f', 'overleaf', ['overleaf.com'], ['overleaf', 'writelatex'], 'https://www.overleaf.com/user/subscription', []),
    'grammarly': ('Grammarly', 'work', '#0f8a6a', 'grammarly', ['grammarly.com'], ['grammarly'], 'https://account.grammarly.com/subscription', []),
    'setapp': ('Setapp', 'work', '#3b3440', 'setapp', ['setapp.com'], ['setapp'], 'https://my.setapp.com/', []),
    'zoom': ('Zoom', 'work', '#0b5cff', 'zoom', ['zoom.us', 'zoom.com'], ['zoom.us', 'zoom video', 'zoom workplace'], 'https://zoom.us/billing', []),
    'slack': ('Slack', 'work', '#4a154b', 'slack', ['slack.com'], ['slack'], 'https://slack.com/', []),
    'linear': ('Linear', 'work', '#5e6ad2', 'linear', ['linear.app'], ['linear orbit', 'linear.app'], 'https://linear.app/settings/billing', []),
    'todoist': ('Todoist', 'work', '#d1382c', 'todoist', ['todoist.com', 'doist.com'], ['todoist', 'doist'], 'https://app.todoist.com/app/settings/subscription', []),
    'raycast': ('Raycast', 'work', '#d94848', 'raycast', ['raycast.com'], ['raycast'], 'https://www.raycast.com/settings', []),
    'readwise': ('Readwise', 'work', '#4a4a4f', '', ['readwise.io'], ['readwise'], 'https://readwise.io/account', []),
    'flomo': ('flomo', 'work', '#2ea56a', '', ['flomoapp.com'], ['flomo', '浮墨笔记'], 'https://v.flomoapp.com/', []),
    'wps': ('WPS 会员', 'work', '#d23b2b', '', ['wps.cn', 'wps.com'], ['wps会员', 'wps 会员', 'wps超级会员', '金山办公', 'wps'], 'https://vip.wps.cn/', []),
    'baidupan': ('百度网盘', 'work', '#2c7be5', 'baidu', [], ['百度网盘', '度小满网盘'], 'https://pan.baidu.com/', []),
    'nordvpn': ('NordVPN', 'work', '#3d6bdb', 'nordvpn', ['nordvpn.com', 'nordaccount.com', 'nordsec.com'], ['nordvpn', 'nord security', 'nordvpn.com'], 'https://my.nordaccount.com/', []),
    'expressvpn': ('ExpressVPN', 'work', '#c02b2f', 'expressvpn', ['expressvpn.com'], ['expressvpn'], 'https://www.expressvpn.com/subscriptions', []),
    'surfshark': ('Surfshark', 'work', '#14817a', 'surfshark', ['surfshark.com'], ['surfshark'], 'https://my.surfshark.com/', []),
    'proton': ('Proton', 'work', '#6d4aff', 'proton', ['proton.me', 'protonmail.com'], ['proton ag', 'protonmail', 'protonvpn', 'proton mail', 'proton unlimited'], 'https://account.proton.me/', []),
    'ticktick': ('滴答清单', 'work', '#4772fa', 'ticktick', ['ticktick.com', 'dida365.com'], ['滴答清单', 'ticktick', 'dida365'], 'https://dida365.com/webapp/#settings/premium', []),
    # 影音娱乐
    'netflix': ('Netflix', 'media', '#d30813', 'netflix', ['netflix.com'], ['netflix'], 'https://www.netflix.com/account', []),
    'disneyplus': ('Disney+', 'media', '#0e47ba', '', ['disneyplus.com', 'disneyplusmail.com'], ['disney+', 'disney plus', 'disneyplus'], 'https://www.disneyplus.com/account', []),
    'prime': ('Amazon Prime', 'media', '#0f79af', 'amazonprime', [], ['amazon prime', 'prime video', 'prime membership', 'amzn prime', 'amazon prime*'], 'https://www.amazon.com/mc', []),
    'youtube': ('YouTube Premium', 'media', '#d90000', 'youtube', ['youtube.com'], ['youtube premium', 'youtube music', 'youtubepremium', 'google youtube'], 'https://www.youtube.com/paid_memberships', []),
    'spotify': ('Spotify', 'media', '#168d40', 'spotify', ['spotify.com'], ['spotify'], 'https://www.spotify.com/account/subscription/', []),
    'applemusic': ('Apple Music', 'media', '#e0344c', 'applemusic', [], ['apple music'], 'https://support.apple.com/billing', []),
    'appletv': ('Apple TV+', 'media', '#1d1d1f', 'appletv', [], ['apple tv+', 'apple tv'], 'https://support.apple.com/billing', []),
    'appleone': ('Apple One', 'media', '#1d1d1f', 'apple', [], ['apple one'], 'https://support.apple.com/billing', []),
    'dazn': ('DAZN', 'media', '#1d1d1f', 'dazn', ['dazn.com'], ['dazn'], 'https://www.dazn.com/account', []),
    'nowtv': ('NOW', 'media', '#00727a', '', ['nowtv.it', 'nowtv.com'], ['now tv', 'nowtv', 'sky now'], 'https://www.nowtv.it/', []),
    'crunchyroll': ('Crunchyroll', 'media', '#d9620b', 'crunchyroll', ['crunchyroll.com'], ['crunchyroll'], 'https://www.crunchyroll.com/account/membership', []),
    'twitch': ('Twitch', 'media', '#7c3aed', 'twitch', ['twitch.tv'], ['twitch', 'twitch interactive'], 'https://www.twitch.tv/subscriptions', []),
    'audible': ('Audible', 'media', '#c26a00', 'audible', ['audible.com', 'audible.it'], ['audible'], 'https://www.audible.com/account', []),
    'bilibili': ('哔哩哔哩大会员', 'media', '#d64f7a', 'bilibili', ['bilibili.com'], ['哔哩哔哩', 'bilibili', '大会员', 'b站大会员'], 'https://account.bilibili.com/account/big', []),
    'iqiyi': ('爱奇艺', 'media', '#0a9e35', '', ['iqiyi.com'], ['爱奇艺', 'iqiyi'], 'https://vip.iqiyi.com/', []),
    'tencentvideo': ('腾讯视频', 'media', '#e0610a', '', [], ['腾讯视频'], 'https://film.qq.com/', []),
    'youku': ('优酷', 'media', '#1b7fe0', '', ['youku.com'], ['优酷', 'youku'], 'https://vip.youku.com/', []),
    'mangotv': ('芒果 TV', 'media', '#d9620b', '', ['mgtv.com'], ['芒果tv', '芒果 tv', 'mgtv'], 'https://www.mgtv.com/', []),
    'netease': ('网易云音乐', 'media', '#c8171e', 'neteasecloudmusic', [], ['网易云音乐', '黑胶vip'], 'https://music.163.com/', []),
    'qqmusic': ('QQ 音乐', 'media', '#198f4e', '', [], ['qq音乐', 'qq 音乐', '绿钻'], 'https://y.qq.com/', []),
    'ximalaya': ('喜马拉雅', 'media', '#d9502c', '', ['ximalaya.com'], ['喜马拉雅'], 'https://www.ximalaya.com/', []),
    'xbox': ('Xbox Game Pass', 'media', '#107c10', '', [], ['xbox game pass', 'game pass', 'xbox'], 'https://account.microsoft.com/services', []),
    'psplus': ('PlayStation Plus', 'media', '#0064b0', 'playstation', ['playstation.com', 'sonyentertainmentnetwork.com'], ['playstation plus', 'ps plus', 'playstation network', 'playstation'], 'https://www.playstation.com/', []),
    'nintendo': ('Nintendo Switch Online', 'media', '#d3000f', 'nintendoswitch', ['nintendo.com', 'nintendo.net'], ['nintendo switch online', 'nintendo'], 'https://accounts.nintendo.com/', []),
    # 生活
    '88vip': ('88VIP', 'life', '#d9480f', 'taobao', [], ['88vip'], 'https://www.taobao.com/', []),
    'jdplus': ('京东 PLUS', 'life', '#c4242b', '', [], ['京东plus', '京东 plus', 'plus会员'], 'https://plus.jd.com/', []),
    'linkedin': ('LinkedIn Premium', 'life', '#0a66c2', 'linkedin', ['linkedin.com'], ['linkedin'], 'https://www.linkedin.com/premium/', []),
    'x': ('X Premium', 'life', '#1d1d1f', 'x', ['x.com', 'twitter.com'], ['x premium', 'x corp', 'twitter', 'twitter blue'], 'https://x.com/settings/subscriptions', []),
    'telegram': ('Telegram Premium', 'life', '#1f86bd', 'telegram', [], ['telegram premium', 'telegram'], 'https://telegram.org/', []),
    'duolingo': ('Duolingo', 'life', '#3f8a02', 'duolingo', ['duolingo.com'], ['duolingo', '多邻国'], 'https://www.duolingo.com/settings/super', []),
    'strava': ('Strava', 'life', '#d94100', 'strava', ['strava.com'], ['strava'], 'https://www.strava.com/account', []),
    'keep': ('Keep', 'life', '#3b2f4a', '', [], ['keep会员', 'keep 会员'], '', []),
    'patreon': ('Patreon', 'life', '#1d1d1f', 'patreon', ['patreon.com'], ['patreon'], 'https://www.patreon.com/settings/memberships', []),
    'medium': ('Medium', 'life', '#1d1d1f', 'medium', ['medium.com'], ['medium.com', 'medium membership', 'a medium corporation'], 'https://medium.com/me/settings/membership', []),
    'substack': ('Substack', 'life', '#d9560b', 'substack', ['substack.com'], ['substack'], 'https://substack.com/settings', [], 'multi'),
    'nyt': ('纽约时报', 'life', '#1d1d1f', 'newyorktimes', ['nytimes.com'], ['new york times', 'nytimes'], 'https://myaccount.nytimes.com/', []),
    'economist': ('经济学人', 'life', '#d3130b', '', ['economist.com'], ['the economist', 'economist'], 'https://myaccount.economist.com/', []),
    # 通信
    'iliad': ('iliad', 'telecom', '#c1121c', '', ['iliad.it', 'iliad.fr'], ['iliad'], 'https://www.iliad.it/account/', []),
    'tim': ('TIM', 'telecom', '#0033a1', '', ['tim.it', 'telecomitalia.it'], ['tim spa', 'tim s.p.a', 'telecom italia'], 'https://www.tim.it/', []),
    'vodafone': ('Vodafone', 'telecom', '#d30000', 'vodafone', ['vodafone.it', 'vodafone.com'], ['vodafone'], 'https://www.vodafone.it/', []),
    'windtre': ('WINDTRE', 'telecom', '#d95f00', '', ['windtre.it'], ['windtre', 'wind tre'], 'https://www.windtre.it/', []),
    'fastweb': ('Fastweb', 'telecom', '#b38600', '', ['fastweb.it'], ['fastweb'], 'https://www.fastweb.it/', []),
    'homobile': ('ho. Mobile', 'telecom', '#5b3fa0', '', ['ho-mobile.it'], ['ho mobile', 'ho. mobile', 'ho-mobile'], 'https://www.ho-mobile.it/', []),
    'chinamobile': ('中国移动', 'telecom', '#0a7dc2', '', ['10086.cn'], ['中国移动'], 'https://www.10086.cn/', []),
    'chinaunicom': ('中国联通', 'telecom', '#d3130b', '', ['10010.com'], ['中国联通'], 'https://www.10010.com/', []),
    'chinatelecom': ('中国电信', 'telecom', '#1757b8', '', ['189.cn'], ['中国电信'], 'https://www.189.cn/', []),
}
CATEGORIES = {'ai': 'AI', 'dev': '开发与云', 'work': '效率软件', 'media': '影音娱乐', 'telecom': '通信', 'life': '生活', 'other': '其他'}

# 默认是品牌色底 + 白色图形；这里列出需要彩色或反色的：key: (来源:图标, 底色, 单色图形的颜色)
TILES = {
    'google-ai': ('lobe:gemini-color', '#fff'), 'cursor': ('lobe:cursor', '#111', '#fff'), 'midjourney': ('lobe:midjourney', '#fff', '#111'),
    'perplexity': ('lobe:perplexity-color', '#fff'), 'runway': ('lobe:runway', '#111', '#fff'), 'grok': ('lobe:grok', '#111', '#fff'), 'openrouter': ('lobe:openrouter', '#fff', '#6467f2'),
    'windsurf': ('lobe:windsurf', '#0b7a6b', '#fff'), 'kimi': ('lobe:kimi', '#111', '#fff'), 'zhipu': ('lobe:zhipu-color', '#fff'), 'minimax': ('lobe:minimax-color', '#fff'), 'manus': ('lobe:manus', '#fff', '#111'),
    'lovable': ('lobe:lovable-color', '#fff'), 'elevenlabs': ('lobe:elevenlabs', '#fff', '#111'), 'huggingface': ('lobe:huggingface-color', '#fff'),
    'tencentcloud': ('lobe:tencentcloud-color', '#fff'), 'aliyun': ('lobe:alibabacloud-color', '#fff'), 'cloudflare': ('lobe:cloudflare-color', '#fff'),
    'figma': ('logos:figma', '#1e1e1e'), 'notion': ('logos:notion-icon', '#fff'), 'slack': ('logos:slack-icon', '#fff'), 'microsoft365': ('logos:microsoft-icon', '#fff'),
    'googleone': ('logos:google-one', '#fff'), 'workspace': ('logos:google-icon', '#fff'), 'googlecloud': ('logos:google-cloud', '#fff'), 'netflix': ('logos:netflix-icon', '#111'),
    'obsidian': ('logos:obsidian-icon', '#1e1e1e'), 'spotify': ('si:spotify', '#121212', '#1ed760'), 'youtube': ('si:youtube', '#fff', '#f00'), 'aws': ('si:amazonwebservices', '#232f3e', '#ff9900'),
    'icloud': ('si:icloud', '#fff', '#3693f3'), 'crunchyroll': ('si:crunchyroll', '#fff', '#f47521'), 'patreon': ('si:patreon', '#fff', '#111'), 'supabase': ('si:supabase', '#1c1c1c', '#3ecf8e'),
}


def tile(source, bg, fg, folders):
    """拼成一张带底色的方形 SVG，圆角交给 CSS。"""
    simple, logos, lobe = folders
    kind, name = source.split(':')
    if kind == 'logos':
        icon = logos['icons'][name]
        box, body = f"0 0 {icon.get('width', logos.get('width', 256))} {icon.get('height', logos.get('height', 256))}", icon['body']
    else:
        text = ((simple if kind == 'si' else lobe) / f'{name}.svg').read_text(encoding='utf-8')
        box, body = re.search(r'viewBox="([^"]+)"', text)[1], re.search(r'<svg[^>]*>(.*)</svg>', text, re.S)[1]
        body = re.sub(r'<title>.*?</title>', '', body)
    paint = f' fill="{fg}" color="{fg}"' if fg else ''
    return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 48 48"><path fill="{bg}" d="M0 0h48v48H0z"/>'
            f'<svg x="11" y="11" width="26" height="26" viewBox="{box}"{paint}>{body}</svg></svg>')


if __name__ == '__main__':
    root = Path(__file__).resolve().parent.parent
    folders = Path(sys.argv[1]), json.loads(Path(sys.argv[2]).read_text(encoding='utf-8')), Path(sys.argv[3])
    brands = root / 'icons/brands'
    brands.mkdir(exist_ok=True)
    out = {}
    for key, (name, cat, color, slug, domains, words, url, plans, *flag) in S.items():
        item = dict(name=name, cat=cat, color=color, domains=domains, words=words, url=url,
                    plans=[dict(name=n, amount=round(a * 100), currency=c, unit=u) for n, a, c, u in plans])
        source, bg, *fg = TILES.get(key) or ((f'si:{slug}', color, '#fff') if slug else ('', ''))
        if source:
            item['icon'] = True
            (brands / f'{key}.svg').write_text(tile(source, bg, fg[0] if fg else '', folders), encoding='utf-8', newline='\n')
        if flag:
            item[flag[0]] = True
        out[key] = item
    text = json.dumps({'categories': CATEGORIES, 'services': out}, ensure_ascii=False, separators=(',', ':'))
    (root / 'catalog.json').write_text(text, encoding='utf-8', newline='\n')
    print(len(out), 'services,', len(text) // 1024, 'KB')
