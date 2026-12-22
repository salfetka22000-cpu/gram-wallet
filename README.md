# GRAM Wallet

Telegram bot + Telegram Mini App. **GRAM are virtual demo units only**: no blockchain, deposits, cash value, or real-money transfers.

## Features in this starter
- `/start`, `/help`
- `/check <amount> [ru|en]`: reserves the creator's virtual balance; first other Telegram user to press Claim receives the amount.
- `/setlang <ru|en>`
- `/setbalance <amount>`: sets the caller's own demo balance.
- `/addtx <+/-amount> [title]`: changes the caller's balance and records the operation.
- `/deltx <id|last|all>`, `/txs`
- `/setbanner <amount>`: reply to an animated GIF with this command.
- `/banners`, `/delbanner <amount>`, `/setname <name>`
- `/health` endpoint and Mini App starter UI.

## Deploy to Railway
1. Push this folder to your **private** GitHub repository.
2. In Railway, create a project from that GitHub repository.
3. Add a PostgreSQL service. Railway usually exposes `DATABASE_URL`; add it to the app service if it is not automatically shared.
4. In the app service Variables, set:
   - `BOT_TOKEN` = token from BotFather (keep secret)
   - `BOT_USERNAME` = bot username without `@`
   - `MINI_APP_SHORT_NAME` = short name of the Main Mini App from BotFather
   - `WEBAPP_URL` = public Railway domain for this service, e.g. `https://your-app.up.railway.app`
   - `DATABASE_URL` = PostgreSQL connection string
5. Generate a public domain for the app service. Set `WEBAPP_URL` to that exact HTTPS domain and redeploy.
6. In BotFather, use `/setdomain` and set the same HTTPS domain for the Mini App domain if Telegram requests it.

## Local run
Python 3.11+:
```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Fill BOT_TOKEN, DATABASE_URL, WEBAPP_URL
python -m app.main
```

## Important notes before public use
- The Mini App in this starter is a visual shell. It does not yet read balances from the database or verify Telegram `initData`; do not treat it as an authenticated financial interface.
- `/setbalance` and `/addtx` are intentionally self-service demo controls, so users can create virtual units. This is not a trusted ledger.
- Check claims are transactionally locked in PostgreSQL so only one claimant can win.
- This is a starter implementation, not audited production software. Add rate limits, admin/moderator controls, abuse reporting, data retention rules, and Telegram Mini App `initData` verification before wider deployment.
- Bot must be added to groups. Commands work without reading all group messages; no need to disable Telegram privacy mode for this command-based workflow.
