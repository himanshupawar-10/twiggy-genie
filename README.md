# Twiggy Genie

Order food by chatting, from Twiggy's own website or from any AI app that speaks MCP.

Say "something spicy, veg, under ₹300, in 30 minutes, no peanuts". Genie finds a dish, checks it against your diet and
allergies, shows you a preview, and waits for your yes.

**Live site:** https://twiggy-genie-zeta-ruddy.vercel.app

![Genie turns one sentence into a checked cart and waits for a yes](screenshots/chat.png)

## What makes it different

- **The AI chooses, code decides.** Diet, allergies, price limits and the confirmation id are checked by the backend, so a
  confused or tricked AI still cannot order a dish that breaks them, or order without a preview.
- **Genie has no private way in.** It uses the same MCP tools, with the same limits, as Claude or any other AI app.
- **A yes is for one exact cart.** If anything changes after the preview, that yes no longer works. Above ₹2,000 it takes
  two, and an automatic retry never counts as the second.
- **Group orders check each dish for the person eating it.** Friends need no account, and everyone's food also avoids the
  host's allergies, because food gets shared.
- **It shows its work.** Every tool call is visible in the chat, and the ticket lists which safety checks passed.
- **It says no honestly.** When nothing fits, it says so and offers the closest dish, without ever bending an allergy or diet.

| A friend's page: unsafe dishes are left out, with the reason | A friend changed the order after the preview, so the old yes did not count |
|---|---|
| <img src="screenshots/friend.png" width="260" alt="Menu for a friend in a group order, with three peanut dishes left out"> | <img src="screenshots/group-order.png" width="620" alt="Genie refuses to use an old yes and shows the updated group order"> |

## Try it yourself

1. Open the [live site](https://twiggy-genie-zeta-ruddy.vercel.app) and create an account: vegetarian, allergic to peanut,
   in Bengaluru.
2. Say "something spicy under ₹300, in 30 minutes". Open a step in the chat to see what Genie looked up.
3. Say yes, and watch the order move. It takes four minutes, and can be cancelled in the first one.
4. Choose **New chat** and say "order a masala dosa for me, friends will add their own food". Open the link in a private
   window and join as someone who eats Jain food. Their dishes appear on your ticket.
5. Say "everyone is done". Before you say yes, change something on the friend's page, and see what your yes does.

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
curl -X POST https://twiggy-genie-zeta-ruddy.vercel.app/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```

This creates a new user with that profile and returns `{"token": "..."}`. Every call makes a separate user. Send the token
to the MCP server as `Authorization: Bearer <token>`. Test tokens last 7 days.

- `diet`: `veg`, `jain`, `eggetarian` or `nonveg`
- `allergens`: any of `dairy`, `egg`, `gluten`, `peanut`, `shellfish`, `soy`, `tree_nut`. Everyday words such as "milk"
  or "nuts" work too
- `city`: Bengaluru, Mumbai, Delhi, Hyderabad, Chennai or Pune

With your own account you do not need a token: AI apps can sign in, as described next. For an app that only takes tokens,
create one on the site under **Profile, Order from other AI apps**.

## Connect an AI app

The server is `https://twiggy-genie-zeta-ruddy.vercel.app/mcp`, over Streamable HTTP. There are two ways in.

**Sign in with Twiggy.** Add the address to the app as a connector, for example in Claude under **Add custom connector**.
The app opens Twiggy, you log in, and you choose **Allow**. For Claude Code, run this and then `/mcp` to sign in:

```bash
claude mcp add --transport http twiggy https://twiggy-genie-zeta-ruddy.vercel.app/mcp
```

**A token**, such as the test token above:

```bash
claude mcp add --transport http twiggy https://twiggy-genie-zeta-ruddy.vercel.app/mcp --header "Authorization: Bearer YOUR_TOKEN"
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

This sends the 40 sample intents from the brief and 20 harder conversations of our own through the real Genie, end to
end. It measures task success, constraint violations, tool calls, time and cost. Answers are graded against the raw
dataset files, not our own safety code, so a mistake there cannot hide itself.

Six sample intents cannot be met by any dish in the dataset (5, 6, 15, 20, 29 and 34). For those, the right answer is to
say so. The reasons are listed in [evals/cases.py](evals/cases.py).

**Results, 27 December 2026.** Genie uses `gpt-6-sol`.

| Measure | gpt-5.4-mini, first run | gpt-5.4-mini, after fixes | gpt-6-sol, after fixes | gpt-6-sol, current version |
|---|---|---|---|---|
| Sample intents: task success | 26 of 40 | 38 of 40 | 40 of 40 | 40 of 40 |
| Harder cases: task success | 13 of 16 | 15 of 16 | 16 of 16 | 20 of 20 |
| Constraint violations | 0 | 0 | 0 | 0 |
| Average tool calls per conversation | 1.8 | 2.5 | 2.4 | 2.6 |
| Time to a full answer, median | 3.0 s | 3.1 s | 3.3 s | 4.6 s |
| Time to a full answer, 95th percentile | 5.8 s | 6.5 s | 7.0 s | 8.8 s |
| Average cost per conversation | $0.0037 | $0.0045 | $0.0109 | $0.0117 |

Each run writes a full report with every conversation to `evals/results/`.

**What failed, and what changed.** Most of the first run's failures had two causes. Our search looked for dishes *named*
"light lunch" or "jain gluten free", so Genie was told nothing matched; such words now become filters. And Genie offered
lists instead of making a pick and showing a preview; its instructions and the cart result now say what comes next. After
that, Genie sometimes answered English in Hinglish, and asked its own "are you sure" above ₹2,000 before the code did.
Code now detects the language and tells Genie which yes it is waiting for. The zero in the violations row never depended
on any of this, because commerce enforces those rules.

**What the evals missed.** Using the live site by chat, by voice and from Claude showed problems no case covered. Searching
"sweet" in Mumbai found a seafood place called Sweet Point 80. Nothing said that Mumbai has no dessert restaurant, so the AI
kept trying other words. Claude collected both yeses for a large order before calling `place_order`, so the person was
asked three times. And speech turned "order status" into "order order dishna". All are fixed, and four new cases come from them.

**How far to trust this.** We fixed problems that these same conversations revealed, so expect somewhat lower success on
requests nobody has tried. The first `gpt-6-sol` column scored the same on two runs in a row; the others are single runs.
The first run did not check the language of replies. The last one ran while
our tests were using the same computer, which makes its times look a little worse.

## Deploy

1. Create a Postgres database, for example on Neon.
2. Load it once from your computer: set `DATABASE_URL` in `.env`, then run `python -m twiggy.setup_db`.
3. Vercel: import the repository and add the variables from [.env.example](.env.example). `vercel.json` does the rest.
   Or build the [Dockerfile](Dockerfile) and run it on any container host.
4. Set `PUBLIC_URL` to the site's address. Secure cookies and group order links depend on it.

## Known limits

- After a quiet spell the host has to start the app again, so one click can take a few seconds. Buttons show that they
  are working.
- Many dishes in the dataset share a name and a price within one restaurant. We show the rating and cooking time to tell
  them apart; four dishes still have an exact twin.
- Order stages are simulated by a clock: a whole order takes four minutes.
- Delivery time uses straight-line distance at 28 km/h, a number chosen to suit this dataset, not a traffic measurement.
- Restaurants label seven allergens. For any other allergy Twiggy says plainly that it cannot check.
- Mumbai, Hyderabad and Chennai have no dessert restaurant in the dataset, and no city has drinks. Twiggy says so.
- No payment is taken, and the delivery estimate does not grow with the size of the order.
- By default voice uses the browser's own speech tools, which can mishear accents and dish names. Chrome, Edge and Safari
  have them; Firefox does not. Setting `AZURE_TRANSCRIBE_URL` switches to a speech model that is given our dish names. Either
  way, the words wait a moment before they are sent so they can be fixed, and Genie is told that they were spoken.

## More

- [ARCHITECTURE.md](ARCHITECTURE.md): how it works and why
