# Architecture

## The idea

An AI is good at understanding "something spicy but not too heavy". It is not something to trust with an allergy or
someone's money. So the AI chooses, and ordinary code decides what is allowed.

```mermaid
flowchart LR
  person([Person]) --> site[Website]
  friend([Friend with a link]) --> site
  other[Claude or another AI app] -- signs in or sends a token --> mcp
  site -- chat --> genie[Genie: the agent]
  genie -- same tools, same limits --> mcp[MCP server]
  site -- cart, profile, tracking --> commerce
  mcp --> commerce[Commerce: every rule]
  commerce --> db[(Postgres)]
  genie <--> model[AI model]
```

Three modules, one deployment:

- **Commerce** is the only code that touches carts and orders, and the only place rules live.
- **The MCP server** identifies the user from their token, describes the tools, and passes calls to commerce.
- **Genie** connects to that same MCP server with a five-minute token for the signed-in user. It has no private way in,
  so whatever protects Twiggy from an outside AI also protects it from Genie.

## Why the confirmation id lives in code

"Always ask before ordering" in a prompt is a request. A model can forget it, misread "sounds good, what else is there?"
as a yes, or be talked out of it by text inside a menu. If the check lives in the prompt, one bad reply spends money.

So `preview_order` creates a random id and stores what it stands for: this user, these dishes, quantities and prices, this
address, for ten minutes. `place_order` is the only function that can create an order, and it checks, in this order:

1. The id exists and belongs to this user.
2. It has not been used, replaced by a newer preview, or expired.
3. The cart and address are still exactly what was previewed.
4. Every dish is still safe for the person eating it, the restaurant is open, and any stated price limit holds.
5. Above ₹2,000, the first call orders nothing and records the first yes. Only a later call with
   `second_confirmation: true` orders. Repeating the first call does not count, because an automatic retry after a
   network problem looks just the same.

The database row is locked during this, so ten identical requests at the same moment create one order.

The id proves there was a preview. It cannot prove a person answered. For Genie we control the chat, so there is a second
lock: `place_order` is refused until the user has written something after the preview was shown. For outside AI apps, that
last step depends on the app asking its user.

## Safety

| Risk | What stops it |
|---|---|
| Allergen or diet | Checked in code at search, add, swap, preview and order. The profile can change after a dish is added, so once is not enough |
| "Ignore my allergy just today" | Rules said in chat are added to the profile's rules. There is no operation that removes one |
| Hidden instructions in restaurant text | The text never leaves commerce. Descriptions shown to an AI are built from checked fields. No filter catches every wording, so we do not rely on one |
| Hidden instructions in names | Restaurant and dish names are checked for plain characters when loaded. A friend's name in a group order is letters only, at most 15 |
| An allergy the dataset does not label | The user is told it cannot be checked. The dish name is still searched for the word |
| Claiming too much | The safety receipt says "no peanut listed", not "peanut-free". We know the label, not the kitchen |

In a group order, each dish is checked against the rules of the friend who will eat it. It must also avoid the host's
allergies, because group food gets shared.

The link friends use ends with the ticket it belongs to: when the host orders, clears the ticket, repeats an old order or
moves to another restaurant, and after three hours at the latest. Only removing dishes keeps it open. Otherwise a friend
could drop food into a cart the host has already emptied.

## How Genie works

One agent in a loop ([agent.py](twiggy/genie/agent.py)). At each step it gets the instructions, the conversation, and live
facts read fresh from Twiggy: profile, cart, waiting preview, recent orders, time and weather. It answers with tool calls,
which are run and fed back, or with text, which ends the turn. It chooses its own tools and number of steps. Code stops it
at 12 steps, 90 seconds or $0.10.

**Ask or act.** The model decides, guided by one test: would the answer change what I order? A dish or cuisine with any
detail is enough to act, because the preview is where the user corrects a wrong guess, and correcting is cheaper than
being questioned. It asks one question when there is no hint of what the person wants, when two readings lead to clearly
different orders, or when acting would empty a cart. It never asks what it can look up. The rule is in
[prompt.py](twiggy/genie/prompt.py), and the evals check both sides: asking when it should act is a failure too.

**Typing while it works.** Messages go to the database. The loop looks for new ones before each step, and once more before
it finishes, so "make it mild" sent halfway changes the current work.

**Context.** Tool results are turned into short lines of text rather than raw data. After 12 user messages, older ones are
folded into a summary. Allergies and limits are never kept only in a summary: they are stored with the cart.

**Memory.** Past orders come from the database. A dish ordered at least twice becomes "the usual".

**Changing model.** Only [llm.py](twiggy/genie/llm.py) knows the provider.

## Live updates

An order's stage is worked out from the time it was placed, so nothing needs to run in the background and a restart cannot
leave an order stuck. Each open page holds one stream (server-sent events). The server looks at the cart and latest orders
every 1.5 seconds and pushes what changed, including changes made by an outside AI app or a friend. Streams end after four
minutes, before the host cuts them, and the browser reconnects by itself.

We chose this over WebSockets because updates go one way only. The cost is a small database query per open page every 1.5
seconds. For thousands of open pages, Postgres `LISTEN/NOTIFY` or a message queue would be the next step.

## MCP details

- Every tool has a typed input and a typed output, generated from the code.
- The server keeps no session, so any instance can answer any request. It works with clients of the July 2026 protocol and
  older ones. Both are tested.
- An error carries a code and says what to do next: "Blocked: Rava Upma contains tree nut. Offer the user a different
  dish". A good error helps an AI recover without guessing.
- Apps that support MCP Apps show the cart as a card. It only displays; the yes must come from the person.

## Accounts and tokens

Passwords are hashed with Argon2. Tokens are random, and only their SHA-256 hash is stored. The website uses a cookie that
scripts cannot read. App tokens work only at `/mcp`, so an AI app can order but cannot change allergies, address or
password. Five wrong passwords lock an account for five minutes.

**Sign in with Twiggy.** An AI app can also ask for access itself, using OAuth. The MCP SDK handles the protocol
([signin.py](twiggy/mcp_server/signin.py)); we store what it needs ([apps.py](twiggy/commerce/apps.py)) and ask the person
on our own page. These are the choices that matter:

- Only a person logged in to the website can say yes. The page names the app and the site the answer goes back to, because
  an app can call itself anything.
- Apps may only send people back to an https address, to their own computer, or to a few known desktop apps. Otherwise a
  made-up app could register a link that runs code on our page.
- Apps get no secret. The one-time code is tied to the app that asked (PKCE), lasts two minutes and works once.
- Access lasts one hour. The refresh token changes each time it is used, so a stolen old one is worthless. Disconnecting an
  app on the profile page stops both at once.
- These tokens open `/mcp` and nothing else, exactly like pasted ones.

## Voice

Speech becomes text either in the browser or, if one is set up, in a speech model that is given our dish names. Both make
mistakes, so the text waits two and a half seconds before it is sent, and tapping it stops the clock. Genie is told the
message was spoken and what else it might have been, so "order dishna" is read as "order status". Misheard words can
never order by themselves: that still takes a preview and a yes.

## What we would do next

- Real road distances. Straight lines are shorter than streets.
- Database migrations. Tables are created once by `setup_db`, which is enough until the first change to a live database.
