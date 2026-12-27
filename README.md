# Share Sathi

NSE share market ka personal Telegram bot. Ye aapke Windows computer par chalta hai aur market ki khabar aapke **Telegram** par bhejta hai. Koi browser page nahi hai.

**Apne aap aane wale messages** (Indian time, sirf trading days par)

| Time | Message |
|---|---|
| 8:45 AM | Subah ki report: market khulega ya chhutti hai, pichla close, aur aapki watchlist |
| 9:20 AM | Market khulne ke baad ka haal |
| 3:45 PM | Market band hone ki report: index, breadth, top gainers/losers, sectors, aapka portfolio, watchlist |
| Market time me | Aapka price alert lage, watchlist ka share set kiye % se zyada hile, ya NIFTY 50 har 1% hile |
| Hafte ke aakhri trading day ki shaam | Hafte ki buy list. Paper trading chalu ho to uska hisaab bhi |
| Roz shaam, NSE ka din ka data aane ke baad | Aapke share par rule ka bikri signal, watchlist ke share me rule ka badlav, aur aapke AI model ka portfolio summary (Ollama ho to) |

Chhutti ke din subah ek chhota message aata hai ki aaj market band hai. NSE se data na aaye to bhi message aata hai, aur data wapas aane par bhi.

**Commands** (Telegram me bot ko bhejo)

| Command | Kaam |
|---|---|
| `/market` | Abhi market ka poora haal |
| `/price TCS` | Share ka price. Sirf `TCS` likhna bhi chalega. Naam se bhi: `hdfc bank` |
| `/picks` | Hafte ki buy list |
| `/rule` | Buy list ka rule, aur purane data par uska test |
| `/paper start 50000` | Paper trading shuru: ₹50,000 nakli paise se buy list follow karo |
| `/paper` | Paper trading ka haal |
| `/paper stop` | Paper trading band |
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
| `/check TCS` | Share rule ke hisaab se kaisa hai: 200 din ka average, 6 mahine me NIFTY 50 se aage ya peeche, aur aapke paas ho to bikri signal. Ollama ho to aapke AI model ki raay bhi |
| `/ai` | Aapke laptop ka AI model (Ollama) mila ya nahi |
| `/help` | Saare commands |

Bot sirf aapke Telegram account se baat karta hai. Koi aur aapke bot ko message bhejega to koi jawab nahi jayega.

**Apne saare shares ek saath jodo:** Groww app me Profile → Reports → Stock Holding Statement download karo, aur wo file Telegram par bot ko bhej do. Bot usme se har share, quantity aur average price padh leta hai, aur aapka purana record usse badal deta hai. Excel (.xlsx) aur CSV file chalti hai. Doosre broker ki holdings file bhi chalegi, agar usme share ka naam (ya ISIN ya symbol), quantity aur average price ke columns hon. File na padhi jaye to bot batata hai ki file me kya mila.

> `/buy`, `/sell` aur holdings file sirf aapka hisaab rakhte hain. Bot koi order nahi lagata aur aapke broker account se nahi judta.

## Buy list aur paper trading

Har hafte ke aakhri trading day ki shaam (aam taur par Shukravar), NSE ka din ka data aane ke baad, bot NIFTY 100 me se 5 shares ki list bhejta hai. List ek tay rule se banti hai:
- **Kharid:** share 200 din ke average se upar band ho, pichle 6 mahine me NIFTY 50 se zyada badha ho, aur 6 mahine ke sabse upar ke bhaav se 15% se kam neeche ho. Inme se jo NIFTY 50 se sabse aage hain, wo 5.
- **Bikri:** kharid ke baad ke sabse upar ke bhaav se 15% neeche band ho, ya 200 din ke average ke neeche band ho.
- Kharid aur bikri agle trading day ke opening bhaav par, Groww ke kharche (brokerage, STT, stamp duty, DP charge, GST) ke saath.

`/rule` is rule ka purane data par test dikhata hai, saal dar saal, NIFTY 50 ke saath. NIFTY 50 ka hisaab NIFTYBEES ETF ke bhaav se hota hai, kyunki NSE ke history server par index ka sirf 1 saal ka data hai. Test aaj ki NIFTY 100 list par hai, isliye result asli se thoda achha dikh sakta hai. Rule badalne ka koi command nahi hai, taaki paper trading ke beech rule na badle.

> 25 Nov 2026 tak ke data par (14 Sep 2022 se, ₹50,000 se, tax se pehle) rule har saal +6.9% badha, aur NIFTY 50 (NIFTYBEES) +10.7%. Rule ki sabse badi girawat −28.7% thi, NIFTY 50 ki −15.2%. Yaani is test me rule NIFTY 50 se peeche raha. Bot ye har list ke saath batata hai. Har shaam naye data ke saath test dobara chalta hai, isliye `/rule` ke numbers isse thode alag ho sakte hain.

**Paper trading:** `/paper start 50000` bhejo. Bot ₹50,000 nakli paise se har hafte ki list ke shares agle trading day ke opening bhaav par "khareedta" hai, aur bikri ke rule par "bechta" hai. Utna hi paisa likho jitna asli me lagane ka soch rahe ho, kyunki chhoti raqam par kharche ka hissa zyada hota hai.
- Kharid ya bikri ke din Telegram par message aata hai, aur har hafte ke aakhri trading day ki shaam poora hisaab: nakli portfolio kitna badha, aur utna hi paisa NIFTY 50 me hota to kitna hota.
- 13 hafte baad report card aata hai: kharche ke baad rule NIFTY 50 se aage raha ya nahi, aur girawat purane test se zyada to nahi thi. 13 hafte chhota time hai, isliye ek achha ya bura daur kismat bhi ho sakta hai.
- Har hafte ki list result aane se pehle save hoti hai, aur use badalne ka koi command nahi hai.
- Laptop band raha ho to bhi hisaab sahi rehta hai. Agli baar chalne par bot chhoote hue din NSE se le leta hai.

> Buy list aur paper trading sirf seekhne ke liye hain. Ye pakka nahi hai aur investment advice nahi hai. Bot koi asli order nahi lagata.

Pehli baar app NSE se 5 saal ka data leta hai (lagbhag 2,100 calls, 37 MB). NSE bahut tez poochne par computer ko kuch der ke liye block kar deta hai, isliye app sirf 2 call per second karta hai, aur isme 15–20 minute lagte hain. Uske baad roz shaam bas us din ka data aata hai.

> Data NSE ka hai, 1–3 minute late. Sirf personal use aur seekhne ke liye. Ye investment advice nahi hai. NSE ki shart hai ki ye data commercial kaam ya real-time trading ke liye nahi hai.

## Aapke shares par rule, aur aapka AI model

Buy list wala rule ab aapke apne shares aur watchlist par bhi lagta hai. Bot ek tay rule ka haal batata hai. Share aage badhega ya nahi, ye wo nahi bata sakta.

- **Aapke shares par bikri signal:** roz shaam NSE ka data aane ke baad bot `/portfolio` ke har share par rule ka bikri wala hissa check karta hai: share 200 din ke average ke neeche band hua, ya record me aane ke baad ke sabse upar ke band bhaav se 15% neeche aa gaya. Signal aate hi Telegram par ek baar message aata hai, roz roz nahi. `/portfolio` me bhi us share ke neeche ⚠️ dikhta hai.
- **15% kahan se:** Groww ki holdings file me kharid ki date nahi hoti. Isliye girawat us din se gini jati hai jis din share bot ke record me aaya (file bheji, ya `/buy` kiya). Wahi share aur khareedne par ye date nahi badalti. Poora bechke dobara khareedo to nayi date lagti hai.
- **`/check TCS`:** kisi bhi NSE share ka haal: 200 din ke average se kitna upar ya neeche, 6 mahine me NIFTY 50 se aage ya peeche, 6 mahine ke sabse upar ke bhaav se kitna neeche, aur rule ke hisaab se kharid ki shartein poori hain ya nahi. Share aapke paas ho to bikri signal bhi. Pehli baar kisi naye share ka 5 saal ka data aata hai, isme 10–20 second lagte hain.
- **Watchlist:** watchlist ka koi share rule ki kharid ki sharton me aaye, ya unse bahar jaye, to shaam ko message aata hai. Naya joda share tab tak chup rehta hai jab tak uska haal badle nahi.
- NIFTY 100 ke bahar ke share bhi check hote hain, aur unka data bhi roz shaam aata hai. Par hafte ki buy list me sirf NIFTY 100 ke share aate hain.
- Saare numbers din ke band bhaav ke hain, live price ke nahi.

> Is rule ka purane data par result NIFTY 50 se kam hai (upar dekho, aur `/rule`). Har signal ke saath ye result bhi dikhta hai. Signals sirf aapke apne use ke liye hain. Doosron ko buy/sell signal dene ke liye India me SEBI registration chahiye hota hai, aur NSE ka data bhi sirf personal use ke liye hai.

**Aapka AI model (Ollama):** laptop par [Ollama](https://ollama.com) chal raha ho, to bot aapka model apne aap dhoondh leta hai, kuch set nahi karna padta. Pehle wo model leta hai jo Ollama me already load hai, warna jo aapne sabse baad me download kiya. Embedding wale model chhod diye jaate hain. Koi khaas model chahiye to `SHARESATHI_OLLAMA_MODEL` environment variable me uska naam likho. Bot khud koi model download nahi karta.

- `/check` ke saath model 3–5 line me samjhata hai ki numbers ka matlab kya hai.
- Roz shaam, trading day par, model aapke shares ka chhota summary likhta hai.
- Model ko sirf wahi numbers milte hain jo rule ne nikale, aur use kaha jata hai ki naye numbers na banaye, price ka andaza na lagaye, aur buy/sell na kahe. Phir bhi model galat ho sakta hai, isliye uska har message "AI ki raay" likh ke aata hai. Pakke numbers hamesha upar wale message me hote hain.
- Buy/sell ka signal sirf rule deta hai, model nahi. Model ki apni buy/sell raay ka purane data par sahi test ho hi nahi sakta, kyunki training me wo shayad wahi saal dekh chuka hai.
- Sab kuch aapke laptop par hota hai. Aapke shares ka data kahin aur nahi jaata.
- GPU na ho to ek jawab me 1–2 minute lag sakte hain, aur battery bhi zyada lagti hai. Bot pehle numbers bhejta hai, aur AI ki raay baad me aati hai, taaki baaki commands na rukein.
- Ollama na chal raha ho to bhi sab chalta hai, bas AI wale message nahi aate. `/ai` se dekho model mila ya nahi.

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
8. Telegram par "Jud gaya" message aa jayega. Bas, setup poora. Iske baad app background me chalne lagta hai (neeche step 4).

Token aur aapka chat `data\telegram.json` me save hota hai. Agli baar ye steps nahi aayenge.

> Token password jaisa hota hai. Use kisi ko na bhejo, aur GitHub par upload na karo. `data` folder `.gitignore` me hai, isliye wo apne aap upload nahi hoga. Galti se token kisi ko chala jaye to BotFather me `/revoke` bhejo, `data\telegram.json` delete karo, aur start.bat dobara chalao.

### 4. Chalao: start.bat (sirf ek baar)
Folder me **start.bat** par double-click karo.
- Pehli baar 1–2 minute lagenge, kyunki zaroori packages install hote hain. Phir upar step 3 wala Telegram setup aata hai.
- Setup ke baad Share Sathi **background me** chalne lagta hai, bina kaali window ke. Telegram par "Share Sathi chalu ho gaya" message aata hai, aur kaali window 30 second me apne aap band ho jati hai.

Iske baad start.bat dobara chalane ki zaroorat nahi:
- Laptop restart ho to login karte hi Share Sathi apne aap chalta hai.
- Monday se Friday subah 8:30 baje laptop Sleep me ho to Windows use jagata hai, aur app chalta hai. Charger laga ho ya na ho. Screen band hi rehti hai.
- Trading day par app 8:30 se shaam ka kaam khatam hone tak (zyada se zyada raat 9 baje) laptop ko Sleep me nahi jaane deta. Chhutti ke din ye sirf subah ka message jaane tak hota hai. Uske baad laptop apni normal setting se so jata hai.
- Raat ko laptop **Sleep** karo (Start → Power → Sleep, ya lid band). **Shut down** kiya laptop apne aap on nahi hota.
- Laptop bag me rakhna ho to pehle Shut down karo. Sleep wala laptop bag me bhi 8:30 baje jaag jayega aur garam ho sakta hai.

Pehli baar start.bat aakhir me poochta hai ki wake test karna hai ya nahi. Test me laptop 3 minute baad apne aap jaagta hai aur Telegram par "Wake test" message bhejta hai. Ye test zaroor karo, kyunki har laptop timer se nahi jaagta. Test ka haal `data\wake-test.log` me likha jata hai.

start.bat kabhi dobara chala do to kuch nahi bigadta. App chal raha ho to chalta rehta hai, aur band ho to background me chalu ho jata hai. Share Sathi ka folder kahin aur le jao, to start.bat ek baar dobara chalao, taaki autostart naye folder se chale.

App ke saare messages `data\sharesathi.log` file me jaate hain.

**start.bat Windows me ye badalta hai:**
- Windows Task Scheduler me "Share Sathi" naam ka task banata hai. Isi se app login par aur 8:30 baje chalta hai. Task Scheduler kholke aap use dekh sakte ho.
- Windows ki **Allow wake timers** setting chalu karta hai, charger aur battery dono par. Iske bina Windows laptop ko time par nahi jagata. autostart_off.bat ise wapas pehle jaisa kar deta hai.

Restart ke baad app login karne par hi chalta hai. Windows Update raat me restart kare to bhi login ho jaye, iske liye Settings → Accounts → Sign-in options me **Use my sign-in info to automatically finish setting up after an update** on karo.

Autostart na lag paye (jaise Windows "Access is denied" bole), to app pehle ki tarah isi kaali window me chalta hai. Tab window khuli rehni chahiye, aur laptop Sleep me gaya to app ruk jayega. Autostart ke liye start.bat par right-click karke **Run as administrator** chuno.

### 5. Band karna: stop.bat aur autostart_off.bat
**stop.bat** app ko abhi ke liye band karta hai. Agle login par, ya agli subah 8:30 baje, app phir chalu ho jayega. stop.bat ye bhi batata hai.

- Ye app se kehta hai ki saaf tareeke se band ho jao. 2–3 second me app band ho jata hai. App kaali window me chal raha ho to wo window bhi apne aap band ho jati hai.
- App pehle se band ho to stop.bat bata dega ki kuch band karne ki zaroorat nahi hai.
- App atak gaya ho ya jawab na de, to stop.bat 20 second intezaar karke use zabardasti rok deta hai.
- stop.bat sirf Share Sathi ko band karta hai. Chalta hua app `data\sharesathi.lock` file par lock rakhta hai, aur stop.bat isi lock se pehchanta hai ki app chal raha hai. Lock na mile to wo kisi program ko haath nahi lagata, isliye koi doosra program galti se band nahi hota.

**autostart_off.bat** Share Sathi ko hamesha ke liye band karta hai: Task Scheduler ka task hatata hai, Allow wake timers setting wapas pehle jaisi karta hai, aur app band karta hai. Dobara chalana ho to start.bat chalao. Wo autostart bhi wapas chalu kar dega.

App kaali window me chal raha ho to window khud band kar do, ya usme Ctrl+C dabao. Isme bhi data ka nuksaan nahi hota.

## Dikkat aaye to

| Dikkat | Kya karein |
|---|---|
| "Windows protected your PC" | **More info** dabao, phir **Run anyway**. Ya ZIP par right-click → Properties → **Unblock** tick karo, phir ZIP dobara extract karo. |
| "Python 3.11 ya usse naya version nahi mila" | Upar ka step 1 karo. **Add python.exe to PATH** tick karna zaroori hai. |
| "Telegram ne bot token mana kar diya" | `data\telegram.json` delete karo aur start.bat dobara chalao. Phir naya token daalo. |
| Telegram par message nahi aa rahe | Laptop Sleep me to nahi? start.bat ek baar chalao: app band ho to wo use background me chalu kar dega. Phir Telegram par `/market` bhej ke dekho. |
| "Share Sathi pehle se chal raha hai" | App ek hi baar chalta hai. Doosri kaali window dekho, ya app background me chal raha hoga. **stop.bat** chala ke phir start.bat chalao. |
| App band karna hai | Abhi ke liye **stop.bat**. Hamesha ke liye **autostart_off.bat**. |
| "Access is denied", ya autostart nahi laga | start.bat par right-click karke **Run as administrator** chuno. Tab tak app kaali window me chalta hai. |
| Subah laptop apne aap nahi jaaga | Laptop Sleep me tha, Shut down nahi? Test dobara karne ke liye autostart_off.bat, phir start.bat chalao. start.bat test phir poochega. Test me jaage par subah nahi, to Windows raat me laptop ko Hibernate kar deta hoga: Power Options → Change plan settings → Change advanced power settings → Sleep → **Hibernate after** → Never. Lid band karke test fail ho to lid khuli rakh ke dekho. Kuch naye laptop ("Modern Standby" wale, start.bat batata hai) timer se jaagte hi nahi. |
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
| Buy list, aapke shares, watchlist aur `/check` ke liye roz ka purana data (5 saal) | NSE ka doosra MCP server (`https://mcp.nseindia.in/bhavcopy/cm/mcp`), tools `get_stock_history` aur `get_corporate_actions` (bonus, split, demerger), roz shaam |
| NIFTY 100 ke shares | NSE ki list (`ind_nifty100list.csv`), hafte me ek baar |
| Symbol badalna (jaise ZOMATO → ETERNAL) | NSE ki list (`symbolchange.csv`), hafte me ek baar |

Market band hone ke baad (4:05 PM) app ek baar aakhri data leta hai. Uske baad agle trading day 9:00 AM tak NSE se data nahi maangta, kyunki tab tak data badalta nahi. Poore trading day me lagbhag 54 MB internet lagta hai.

## Code ka structure

```
start.bat              pehli baar setup, phir app background me, restart ke baad bhi (double-click, ek baar)
stop.bat               app abhi ke liye band karo (double-click)
autostart_off.bat      app hamesha ke liye band karo, autostart hatao (double-click)
requirements.txt       Python package (sirf httpx)
requirements-dev.txt   tests ke liye: upar wala package, pytest, aur openpyxl (test ki Excel files banane ke liye)
tests/                 tests (python -m pytest)
.github/workflows/     GitHub par har push ke baad Windows aur Linux par tests
sharesathi/
  __main__.py          shuruaat: python -m sharesathi
  stopper.py           stop.bat ka kaam: saaf band karna
  autostart.py         autostart: Task Scheduler ka task, wake timers, wake test, aur autostart_off.bat ka kaam
  awake.py             kaam ke time laptop ko Sleep me jaane se rokna
  app.py               saare kaam saath me chalata hai: data, bot, messages, buy list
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
  history.py           buy list ke liye NSE se roz ka purana data
  strategy.py          buy list ka rule, Groww ke kharche, aur rule ko din-ba-din chalana
  research.py          roz shaam: data update, rule ka test, hafte ki list, paper trading, aapke shares par signal
  signals.py           ek share rule ke hisaab se kahan hai (/check, aapke shares, watchlist)
  ai.py                aapka local AI model (Ollama): model dhoondhna, aur numbers samjhana
  notifier.py          apne aap aane wale messages aur alerts
  messages.py          messages ka text
```

Developer ke liye: `python -m sharesathi` app ko isi window me chalata hai, aur `python -m sharesathi --stop` use band karta hai (stop.bat yahi chalata hai). start.bat pehle `--setup` (Telegram setup, sirf pehli baar) aur phir `--autostart on` chalata hai. autostart_off.bat `--autostart off` chalata hai. Task Scheduler ka task `pythonw.exe -m sharesathi --background` chalata hai (bina window ke, bina kuch pooche), aur wake test `--wake-test`. `SHARESATHI_AUTOSTART=0` ho to start.bat autostart nahi lagata, aur app window me chalta hai. Tests yahi karte hain. Ollama ka pata `SHARESATHI_OLLAMA_URL` (default `http://127.0.0.1:11434`) aur model `SHARESATHI_OLLAMA_MODEL` (khaali ho to apne aap) se badal sakte ho.

Tests chalane ke liye: `python -m pip install -r requirements-dev.txt`, phir `python -m pytest`. Tests NSE ya Telegram se baat nahi karte. Telegram ki jagah ek nakli local server use hota hai. GitHub Actions har push par yahi tests Windows aur Linux par chalata hai. Windows par wo start.bat, stop.bat aur autostart_off.bat ko bhi chala ke dekhta hai.

## Aage ke steps
2. Har share ka chart aur zyada detail
3. News alerts: achhi ya buri khabar ke mark ke saath
