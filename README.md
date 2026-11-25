# Share Sathi

NSE share market ka personal Telegram bot. Ye aapke Windows computer par chalta hai aur market ki khabar aapke **Telegram** par bhejta hai. Koi browser page nahi hai.

**Apne aap aane wale messages** (Indian time, sirf trading days par)

| Time | Message |
|---|---|
| 8:45 AM | Subah ki report: market khulega ya chhutti hai, pichla close, aur aapki watchlist |
| 9:20 AM | Market khulne ke baad ka haal |
| 3:45 PM | Market band hone ki report: index, breadth, top gainers/losers, sectors, aapka portfolio, watchlist |
| Market time me | Aapka price alert lage, watchlist ka share set kiye % se zyada hile, ya NIFTY 50 har 1% hile |

Chhutti ke din subah ek chhota message aata hai ki aaj market band hai. NSE se data na aaye to bhi message aata hai, aur data wapas aane par bhi.

**Commands** (Telegram me bot ko bhejo)

| Command | Kaam |
|---|---|
| `/market` | Abhi market ka poora haal |
| `/price TCS` | Share ka price. Sirf `TCS` likhna bhi chalega. Naam se bhi: `hdfc bank` |
| `/portfolio` | Aapke shares, lagaya paisa, abhi ki value, aur P&L |
| `/buy TCS 10 3500` | Record me share jodo: 10 share, ₹3,500 par |
| `/sell TCS 5` | Record se 5 share hatao (`/sell TCS all` se saare). Bhaav bhi likho to munafa/nuksaan dikhega: `/sell TCS 5 4100` |
| `/watchlist` | Aapki list ke shares |
| `/add TCS INFY` | Watchlist me share jodo |
| `/remove TCS` | Watchlist se share hatao |
| `/alert TCS above 4000` | Price alert banao (`above` ya `below`) |
| `/alerts` | Saare price alerts dekho |
| `/delalert 3` | Alert number 3 hatao |
| `/move 2` | Watchlist ka share kitne % hile to alert aaye (`/move off` se band) |
| `/help` | Saare commands |

Bot sirf aapke Telegram account se baat karta hai. Koi aur aapke bot ko message bhejega to koi jawab nahi jayega.

**Apne saare shares ek saath jodo:** Groww app me Profile → Reports → Stock Holding Statement download karo, aur wo file Telegram par bot ko bhej do. Bot usme se har share, quantity aur average price padh leta hai, aur aapka purana record usse badal deta hai. Excel (.xlsx) aur CSV file chalti hai. Doosre broker ki holdings file bhi chalegi, agar usme share ka naam (ya ISIN ya symbol), quantity aur average price ke columns hon. File na padhi jaye to bot batata hai ki file me kya mila.

> `/buy`, `/sell` aur holdings file sirf aapka hisaab rakhte hain. Bot koi order nahi lagata aur aapke broker account se nahi judta.

> Data NSE ka hai, 1–3 minute late. Sirf personal use aur seekhne ke liye. Ye investment advice nahi hai. NSE ki shart hai ki ye data commercial kaam ya real-time trading ke liye nahi hai.

## Windows 11 par chalana

### 1. Python install karo (sirf ek baar)
1. https://www.python.org/downloads/windows/ kholo.
2. **Python 3.14** ke neeche **Windows installer (64-bit)** download karo. ARM wala laptop ho to **Windows installer (ARM64)** lo.
3. Installer chalao. Pehli screen par neeche **Add python.exe to PATH** tick karo, phir **Install Now** dabao.

### 2. Code download karo
1. GitHub par is repo ka page kholo, green **Code** button dabao, phir **Download ZIP**.
2. ZIP par right-click karke **Extract All** karo.
3. Nikle hue folder ko `C:\share-sathi` jaisi jagah rakho. OneDrive wale Desktop ya Documents me mat rakho, kyunki OneDrive sync karte waqt app ki database file atak sakti hai.

### 3. Telegram bot banao (sirf ek baar)
`start.bat` pehli baar chalega to ye steps window me bhi dikhenge:
1. Telegram me **@BotFather** search karke kholo.
2. Use `/newbot` bhejo.
3. Bot ka naam likho, jaise `Share Sathi`.
4. Bot ka username likho. Ye `bot` par khatam hona chahiye, jaise `hydra_sharesathi_bot`.
5. BotFather ek token dega, kuch aisa: `123456789:AAHk3...xyz`
6. Token copy karo, `start.bat` wali kaali window me paste karo (right-click ya Ctrl+V), phir Enter dabao.
7. Window ek link dikhayegi, jaise `https://t.me/aapka_bot?start=123456`. Use kholo aur Telegram me **START** dabao.
8. Telegram par "Jud gaya" message aa jayega. Bas, setup poora.

Token aur aapka chat `data\telegram.json` me save hota hai. Agli baar ye steps nahi aayenge.

> Token password jaisa hota hai. Use kisi ko na bhejo, aur GitHub par upload na karo. `data` folder `.gitignore` me hai, isliye wo apne aap upload nahi hoga. Galti se token kisi ko chala jaye to BotFather me `/revoke` bhejo, `data\telegram.json` delete karo, aur start.bat dobara chalao.

### 4. Chalao
Folder me **start.bat** par double-click karo.
- Pehli baar 1–2 minute lagenge, kyunki zaroori packages install hote hain.
- Kaali window khuli rehni chahiye. Use minimize kar sakte ho.
- Laptop sleep me gaya to app bhi ruk jayega. Market time (9:00 AM–4:00 PM) me laptop on rakho.

Window normally chup rehti hai. Usme sirf dikkat ke messages aate hain. App ke saare messages `data\sharesathi.log` file me jaate hain.

### 5. Band karna: stop.bat
Jab bhi app band karna ho, folder me **stop.bat** par double-click karo.

- Ye app se kehta hai ki saaf tareeke se band ho jao. 2–3 second me app band ho jata hai, aur start.bat wali kaali window bhi apne aap band ho jati hai.
- "Share Sathi band ho gaya" message aane ke baad Telegram par koi message nahi aayega. Dobara chalu karne ke liye start.bat chalao.
- App pehle se band ho to stop.bat bata dega ki kuch band karne ki zaroorat nahi hai.
- App atak gaya ho ya jawab na de, to stop.bat 20 second intezaar karke use zabardasti rok deta hai.
- stop.bat sirf Share Sathi ko band karta hai. Chalta hua app `data\sharesathi.lock` file par lock rakhta hai, aur stop.bat isi lock se pehchanta hai ki app chal raha hai. Lock na mile to wo kisi program ko haath nahi lagata, isliye koi doosra program galti se band nahi hota.

Ye bhi chal sakta hai: kaali window khud band kar do, ya usme Ctrl+C dabao. Dono me data ka nuksaan nahi hota.

## Dikkat aaye to

| Dikkat | Kya karein |
|---|---|
| "Windows protected your PC" | **More info** dabao, phir **Run anyway**. Ya ZIP par right-click → Properties → **Unblock** tick karo, phir ZIP dobara extract karo. |
| "Python 3.11 ya usse naya version nahi mila" | Upar ka step 1 karo. **Add python.exe to PATH** tick karna zaroori hai. |
| "Telegram ne bot token mana kar diya" | `data\telegram.json` delete karo aur start.bat dobara chalao. Phir naya token daalo. |
| Telegram par message nahi aa rahe | Kaali window khuli hai? Laptop sleep me nahi hai? Telegram par `/market` bhej ke dekho. |
| "Share Sathi pehle se chal raha hai" | App ek hi baar chalta hai. Doosri kaali window dekho, ya **stop.bat** chala ke phir start.bat chalao. |
| App band karna hai | **stop.bat** par double-click karo. |
| Kuch aur | `data\sharesathi.log` file bhejo. Usme app ke saare messages hote hain. |

## Har saal: NSE holiday list
`sharesathi\holidays.json` me NSE ki trading holidays hain (abhi 2026 ki). NSE har saal December ke aaspaas agle saal ki list deta hai. Nayi list aane par usi format me file me jod do. List na ho to app har weekday ko trading day maanta hai, aur Telegram messages (subah ki report, /market, app chalu hone ka message) me warning aati hai.

## Data kahan se aata hai

| Kya | Kahan se |
|---|---|
| Index: NIFTY 50, VIX, sectors | NSE ka MCP server (`https://mcp.nseindia.in/cmmkt/mcp`), tool `cm_get_live_indices`, market time me har minute |
| Saare shares ke price | Wahi server, tool `cm_get_equity_stocks`, market time me har 2 minute. Ek call me 500 share tak aate hain, isliye A–Z aur 0–9 se shuru hone wale symbols alag-alag maange jaate hain. |
| Company ke naam, aur ETF ko alag karna | NSE ki company list (`EQUITY_L.csv`), din me ek baar |
| Market ka time aur chhutti | `sharesathi\holidays.json` |

Market band hone ke baad (4:05 PM) app ek baar aakhri data leta hai. Uske baad agle trading day 9:00 AM tak NSE se data nahi maangta, kyunki tab tak data badalta nahi. Poore trading day me lagbhag 54 MB internet lagta hai.

## Code ka structure

```
start.bat              app chalu karo (double-click)
stop.bat               app band karo (double-click)
requirements.txt       Python package (sirf httpx)
requirements-dev.txt   tests ke liye: upar wala package, pytest, aur openpyxl (test ki Excel files banane ke liye)
tests/                 tests (python -m pytest)
.github/workflows/     GitHub par har push ke baad Windows aur Linux par tests
sharesathi/
  __main__.py          shuruaat: python -m sharesathi
  stopper.py           stop.bat ka kaam: saaf band karna
  app.py               teen kaam saath me chalata hai: data, bot, messages
  config.py            settings
  holidays.json        NSE ki chhuttiyan
  market_hours.py      market khula hai ya band
  nse_client.py        NSE ke MCP server se baat karta hai
  nse_data.py          data laata hai aur saaf karta hai
  collector.py         background me data update karta hai
  store.py             data, watchlist aur alerts SQLite file me (data\sharesathi.db)
  telegram_setup.py    pehli baar token aur pairing
  telegram_api.py      Telegram Bot API client
  bot.py               aapke commands ka jawab deta hai
  portfolio.py         holdings file padhna, aur aapke shares ka P&L
  notifier.py          apne aap aane wale messages aur alerts
  messages.py          messages ka text
```

Developer ke liye: `python -m sharesathi` app chalata hai, aur `python -m sharesathi --stop` use band karta hai (stop.bat yahi chalata hai).

Tests chalane ke liye: `python -m pip install -r requirements-dev.txt`, phir `python -m pytest`. Tests NSE ya Telegram se baat nahi karte. Telegram ki jagah ek nakli local server use hota hai. GitHub Actions har push par yahi tests Windows aur Linux par chalata hai. Windows par wo start.bat aur stop.bat ko bhi chala ke dekhta hai.

## Aage ke steps
2. Har share ka chart aur zyada detail
3. News alerts: achhi ya buri khabar ke mark ke saath
4. Buy/Hold/Sell signals, 5 saal ke purane data par test karke
5. Computer start hote hi app apne aap chale
