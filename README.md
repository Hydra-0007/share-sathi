# Share Sathi

NSE share market ka personal dashboard. Ye aapke Windows computer par chalta hai aur browser me dikhata hai ki abhi market me kya chal raha hai.

**Step 1 (ye version): Market Now page**
- Market khula hai ya band, aur khulne ya band hone me kitna time bacha hai
- NIFTY 50, NIFTY BANK, INDIA VIX aur baaki main index
- Market breadth: aaj kitne share upar gaye, kitne neeche
- Top gainers, top losers aur most active shares
- Sector heatmap: aaj kaunsa sector chal raha hai

Data NSE ke free servers se aata hai, aur 1–3 minute late hota hai. Market time me index har minute aur saare shares har 2 minute me update hote hain. Page har 30 second me apne aap naya data dikhata hai.

> Sirf personal use aur seekhne ke liye. Ye investment advice nahi hai. NSE ki shart hai ki ye data commercial kaam ya real-time trading ke liye nahi hai.

## Windows 11 par chalana

### 1. Python install karo (sirf ek baar)
1. https://www.python.org/downloads/windows/ kholo.
2. **Python 3.14** ke neeche **Windows installer (64-bit)** download karo. ARM wala laptop ho to **Windows installer (ARM64)** lo.
3. Installer chalao. Pehli screen par neeche **Add python.exe to PATH** tick karo, phir **Install Now** dabao.

### 2. Code download karo
1. GitHub par is repo ka page kholo, green **Code** button dabao, phir **Download ZIP**.
2. ZIP par right-click karke **Extract All** karo.
3. Nikle hue folder ko `C:\share-sathi` jaisi jagah rakho. OneDrive wale Desktop ya Documents folder me mat rakho, kyunki OneDrive sync karte waqt app ki database file atak sakti hai.

### 3. Chalao
Folder me **start.bat** par double-click karo.
- Pehli baar 1–2 minute lagenge, kyunki zaroori packages install hote hain.
- Phir browser me http://127.0.0.1:8765 apne aap khul jayega.
- Kaali window khuli rehni chahiye. Use minimize kar sakte ho. Band karoge to app band ho jayega.
- Laptop sleep me gaya to app bhi ruk jayega. Market time (9:00 AM–4:00 PM) me laptop on rakho.

Agli baar se bas start.bat dobara chalao. App pichla data turant dikhata hai, phir NSE se naya data laata hai.

## Dikkat aaye to

| Dikkat | Kya karein |
|---|---|
| "Windows protected your PC" | **More info** dabao, phir **Run anyway**. Ya ZIP par right-click → Properties → **Unblock** tick karo, phir ZIP dobara extract karo. |
| "Python 3.11 ya usse naya version nahi mila" | Upar ka step 1 karo. **Add python.exe to PATH** tick karna zaroori hai. |
| "Port 8765 par koi aur program chal raha hai" | start.bat ko Notepad me kholo aur `setlocal` wali line ke neeche `set SHARESATHI_PORT=8766` likho. Phir app http://127.0.0.1:8766 par khulega. |
| Page par "NSE server not reachable" | Internet check karo. App khud har minute dobara koshish karta hai. |
| Kuch aur | `data\sharesathi.log` file bhejo. Usme app ke saare messages hote hain. |

## Har saal: NSE holiday list
`sharesathi\holidays.json` me NSE ki trading holidays hain (abhi 2026 ki). NSE har saal December ke aaspaas agle saal ki list deta hai. Nayi list aane par usi format me file me jod do. List na ho to app har weekday ko trading day maanta hai aur page par warning dikhata hai.

## Data kahan se aata hai

| Kya | Kahan se |
|---|---|
| Index: NIFTY 50, VIX, sectors | NSE ka MCP server (`https://mcp.nseindia.in/cmmkt/mcp`), tool `cm_get_live_indices` |
| Saare shares ke price | Wahi server, tool `cm_get_equity_stocks`. Ek call me 500 share tak aate hain, isliye A–Z aur 0–9 se shuru hone wale symbols alag-alag maange jaate hain. |
| Company ke naam, aur ETF ko alag karna | NSE ki company list (`EQUITY_L.csv`), din me ek baar |
| Market ka time aur chhutti | `sharesathi\holidays.json` |

## Code ka structure

```
start.bat              Windows par double-click karke chalao
requirements.txt       Python packages
sharesathi/
  __main__.py          shuruaat: python -m sharesathi
  config.py            settings
  holidays.json        NSE ki chhuttiyan
  market_hours.py      market khula hai ya band
  nse_client.py        NSE ke MCP server se baat karta hai
  nse_data.py          data laata hai aur saaf karta hai
  collector.py         background me data update karta hai
  store.py             data ko SQLite file me save karta hai (data\sharesathi.db)
  views.py             page ke liye data taiyaar karta hai
  web.py               web server (FastAPI)
  static/              page: index.html, app.js, style.css
```

Developer ke liye: `python -m sharesathi --no-browser` browser nahi kholta, aur `--port 8766` doosra port use karta hai.

## Aage ke steps
2. Watchlist aur har share ka page, chart ke saath
3. Telegram par alerts aur roz ke messages
4. News feed, achhi ya buri khabar ke mark ke saath
5. Buy/Hold/Sell signals, 5 saal ke purane data par test karke
6. Computer start hote hi app apne aap chale
