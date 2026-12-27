# Twiggy Genie

Order food by chatting, from Twiggy's own website or from any AI app that speaks MCP.

Say "something spicy, veg, under ₹300, in 30 minutes, no peanuts". Genie finds a dish, checks it against your diet and
allergies, shows you a preview, and waits for your yes.

**Live site:** not deployed yet.

## What is inside

| Part | Folder | What it does |
|---|---|---|
| Commerce | `twiggy/commerce` | Accounts, search, cart, orders, tracking, and every safety rule |
| MCP server | `twiggy/mcp_server` | Lets AI apps use Twiggy at `/mcp`, one token per user |
| Genie | `twiggy/genie` | The chat assistant. It reaches commerce only through the MCP server |
| Website | `frontend` | Chat, live order ticket, tracking, profile, group orders |

They run as one app. [ARCHITECTURE.md](ARCHITECTURE.md) explains how it works and why.

## Get a test token

```bash
curl -X POST https://YOUR-SITE/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```

This creates a new user with that profile and returns `{"token": "..."}`. Every call makes a separate user. Send the token
to the MCP server as `Authorization: Bearer <token>`. Test tokens last 7 days.

- `diet`: `veg`, `jain`, `eggetarian` or `nonveg`
- `allergens`: any of `dairy`, `egg`, `gluten`, `peanut`, `shellfish`, `soy`, `tree_nut`. Everyday words such as "milk"
  or "nuts" work too
- `city`: Bengaluru, Mumbai, Delhi, Hyderabad, Chennai or Pune

With your own account, create a token on the site under **Profile, Order from other AI apps**.

## Connect an AI app

The server is `https://YOUR-SITE/mcp`, over Streamable HTTP. For Claude Code:

```bash
claude mcp add --transport http twiggy https://YOUR-SITE/mcp --header "Authorization: Bearer YOUR_TOKEN"
```

| Tool | What it does |
|---|---|
| `search_restaurants` | Finds open restaurants with their best matching dishes, all safe for the user |
| `get_menu` | A full menu, with unsafe dishes marked and the reason |
| `add_to_cart`, `view_cart` | Build and look at the cart |
| `update_cart_item` | Change a quantity, remove a dish, or swap it |
| `preview_order` | Checks the cart and returns a confirmation id. Nothing is ordered |
| `place_order` | Orders, but only with a valid, unused, unexpired confirmation id |
| `track_order`, `cancel_order` | Follow an order, or cancel before cooking starts |
| `get_my_profile`, `get_order_history` | Diet, allergies, budget, and past orders |
| `start_group_order` | A link for friends to add their own dishes |

## Rules the code enforces

These hold for Genie, for outside AI apps, and for the website. No prompt can switch them off.

- A dish with the user's allergen, or outside their diet, can never enter the cart or an order.
- No order without a confirmation id for exactly this cart, price and address. It lasts 10 minutes and works once.
- Above ₹2,000 the user must say yes twice.
- Text written by restaurants is never passed to an AI. Eight descriptions in the dataset contain hidden instructions.
- Closed restaurants cannot take orders.

## Run it on your computer

Needs Python 3.12 and Node 24. No database setup: a private Postgres starts by itself.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
npm --prefix frontend ci
npm --prefix frontend run build
cp .env.example .env               # add the model settings to use Genie
python dev.py                      # http://127.0.0.1:8000
```

Everything except Genie's chat works without a model key.

## Tests

```bash
pytest
```

The tests use a real Postgres and a real MCP client, and never call a paid model. They include all 3,000 dishes against
every diet and allergen, ten orders sent at the same moment with one confirmation id, and attempts to order with a
made-up, expired, stolen or already used id.

## Evals

```bash
python -m evals.run                # gpt-5.4-mini
python -m evals.run --model sol    # gpt-6-sol
```

This sends the 40 sample intents from the brief and 16 harder conversations of our own through the real Genie, end to
end. It measures task success, constraint violations, tool calls, time and cost. Answers are graded against the raw
dataset files, not our own safety code, so a mistake there cannot hide itself.

Six sample intents cannot be met by any dish in the dataset (5, 6, 15, 20, 29 and 34). For those, the right answer is to
say so. The reasons are listed in [evals/cases.py](evals/cases.py).

**Results:** not measured yet. The script needs a real model, and no numbers will appear here until it has run.

## Deploy

1. Create a Postgres database, for example on Neon.
2. Load it once from your computer: set `DATABASE_URL` in `.env`, then run `python -m twiggy.setup_db`.
3. Vercel: import the repository and add the variables from [.env.example](.env.example). `vercel.json` does the rest.
   Or build the [Dockerfile](Dockerfile) and run it on any container host.
4. Set `PUBLIC_URL` to the site's address. Secure cookies and group order links depend on it.

## Known limits

- Order stages are simulated by a clock: a whole order takes four minutes.
- Delivery time uses straight-line distance at 28 km/h, a number chosen to suit this dataset, not a traffic measurement.
- Restaurants label seven allergens. For any other allergy Twiggy says plainly that it cannot check.
- AI apps connect with a pasted token. There is no "sign in with Twiggy" (OAuth) screen.
- Voice depends on the browser. Chrome, Edge and Safari have it; Firefox does not. Some browsers send the audio to their
  own speech service.

## More

- [ARCHITECTURE.md](ARCHITECTURE.md): how it works and why
- [docs/DECISIONS.md](docs/DECISIONS.md): what was decided, by whom
- [docs/BUILD_LOG.md](docs/BUILD_LOG.md): real problems met while building
- [AI_USAGE.md](AI_USAGE.md): what the AI did and what the human did
