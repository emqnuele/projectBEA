# Donations

← [Skills Overview](overview.md) | [Back to README](../../README.md)

---

## What it does

A donation is the one input that always deserves a reaction. A call to
`POST /webhook/donation` becomes a perception, a roster entry, a person card and
a "right now" fact in one pass. The endpoint takes [its own JSON shape](#the-endpoint),
so a provider whose webhook format differs (Ko-fi, StreamElements, Streamlabs)
needs a relay that translates into it.

**File:** `src/core/skills/donation/surface.py`

---

## Why it always gets through

The donor's `Author` carries the amount in `extra`:

```python
Author(platform="donation", native_id=donor_id,
       extra={"amount": 25.0, "currency": "EUR", "message": "..."})
```

`is_addressed()` reads that and returns `addressed:donation`, which is an
**unconditional react** — past the cooldown, past quiet hours, no score
computed. Cheers from [Twitch](twitch.md) carry `bits` and take the same path.

---

## What one donation writes

```
receive()
    ├─ de-duplicate on event_id           providers retry webhooks
    ├─ roster.record(donation=amount)     the tally
    ├─ people.create_from_entry(...)      promoted immediately, not by the dreamer
    ├─ people.add_fact("donated 25 EUR")  and their message, if any
    ├─ hot.add("X just donated 25 EUR")   a fact she can mention for a while
    └─ bus.put(Perception(salience=1.0, conversation_key="stage"))
```

A donor gets a person card **immediately**, without waiting for a dream, so the
very next thing she says already knows who they are. A donor who already has a
card only gets the new facts. The "just donated" fact stays for 3 hours.

De-duplication matters more than it looks: providers retry, and without
`event_id` tracking a retry would be a second donation, a second thank-you and a
wrong total. Seen ids are kept for 24 hours.

---

## Tools

| Tool | Effect |
|---|---|
| `recall_donors(limit)` | who has given her money and how much, largest first (5 by default) |

With no voice the prompt tells her to thank a donor in writing where she can
reach them.

---

## Small ones, big ones and a goal

- **`react_from`**: below it a donation is still tallied, still makes a card and is
  still in front of her, but goes through the attention gate like an ordinary
  message instead of always getting a reaction.
- **`big_from`**: from here up she is told not to rush past it, and the
  [director](director.md) clips it.
- **`goal`, `goal_amount`, `goal_currency`**: she sees how far it has come on every
  turn, and the donation that reaches it always gets a reaction and says so. Only
  donations in that currency count, and only from when the goal is set. A new name
  or currency starts from zero; changing the amount does not. Cheers and subs from
  Twitch, and super chats and members from YouTube, do not count.

The amounts are compared as numbers, whatever the currency.

---

## The endpoint

```
POST /webhook/donation?secret=<shared secret>
```

```json
{
  "name": "marco",
  "amount": 5.0,
  "currency": "EUR",
  "message": "ciao bea",
  "platform": "kofi",
  "donorId": "optional stable id",
  "eventId": "optional id used to ignore retries"
}
```

Returns `{"status": "perceived"}`, or `{"status": "duplicate"}` when `eventId`
has already been handled. `503` if the skill is off, `401` on a bad secret,
`429` after repeated bad ones.

**Anyone who can reach this endpoint can fake a donation.** A shared secret is
checked whenever one is configured, from the `X-Bea-Secret` header or, for a
provider that can only be given a URL, the `?secret=` query parameter (masked in
the access log). On an exposed server a secret is mandatory: without `DONATION_SECRET`
the endpoint answers `403`. On a local one with no secret it is open to local
callers that send `X-Bea-Request: 1`.

---

## Configuration

```json
"donations": {
  "enabled": false,
  "react_from": 0,
  "big_from": 0,
  "goal": "",
  "goal_amount": 0,
  "goal_currency": "EUR"
}
```

| Key | Description |
|---|---|
| `react_from` | Always reacts from this amount up. `0` for every donation |
| `big_from` | A big one from this amount up. `0` for no difference |
| `goal` | What the money is for |
| `goal_amount` | How much it takes. `0` for no goal |
| `goal_currency` | The currency that counts towards it |
| `instructions` | [Your own instructions](overview.md#your-own-instructions) |
| `secret` | Shared secret checked against the `X-Bea-Secret` header or `?secret=`. Read from the `DONATION_SECRET` env var |
