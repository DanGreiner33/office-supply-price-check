# Checkout helper (ordering Phase 2)

> **Not in use since 23 Dec 2026.** The Orders section, including **Copy checkout request**,
> was taken off the page at the user's request (pull request #19). Saved orders and the
> server's order functions are kept, so it can be brought back. This guide and its dry run
> checklists are kept for reference; the dry runs can't be done until it is.

Claude in Chrome fills the cart for an **approved** order in your own Chrome, where you are
already signed in to the store, and stops before payment. You review the cart and place the
order yourself. The price check app never buys anything and never sees store logins or card
details.

## What you need

- Chrome on the computer you order from, with the Claude in Chrome extension installed and
  signed in.
- You signed in to the store (Walmart, Target, Costco, Sam's Club or Quill) in that Chrome.
  Sign in yourself; Claude never types passwords or codes.
- The order approved in the app's Orders list.

## Steps

1. In the app, find the approved order and click **Copy checkout request**. The request holds
   the order number, store, item, quantity, approved total, the price ceiling and the rules
   below, so it is all Claude needs.
2. Open Claude in Chrome and paste the request.
3. Watch while Claude searches the store, adds the quantity and opens the cart. It then
   reports the product, size or pack, quantity, item subtotal, shipping, tax and total, and
   stops.
4. Check the cart yourself. If it is right, click **Place order** on the store's site.
5. Back in the app, click **Mark ordered** on the order and enter the final total paid.

If anything looks wrong, empty the cart and leave the order as approved, or cancel it.

## Rules Claude follows (also in every copied request)

- Never click Place order, Buy now, Submit, Pay or anything that completes the purchase.
- Never type a password, card number, security code or one-time code. A sign-in page, CAPTCHA
  or verification step means stop and hand over.
- Stay on the named store's site. Don't change the delivery address or payment method.
- Stop and ask if the item, size, pack or quantity differs from the request, if the store
  offers a substitute, or if the full total (including shipping and tax) is more than 10% above
  the approved total. If the page doesn't show a full total yet, say so rather than treat it as
  passing.
- If the cart already has other items, say so before changing anything.

## First dry run checklist (Walmart)

Run this once before using checkout help on real orders. Nothing is bought.

**Before you start**
- [ ] Claude in Chrome installed, signed in, and allowed to use walmart.com.
- [ ] Signed in to Walmart yourself in that Chrome, with the cart **emptied** first.
- [ ] Use **staging** (https://price-check-staging.up.railway.app), so test orders stay out of
      production's Orders list.
- [ ] Pick a cheap, easy-to-identify item, for example `BIC Round Stic pens 10 count`,
      quantity 1.

**Run 1: normal checkout**
1. On staging, type your name, search the item, type the Walmart price you see (lookup is off
   on staging), then **Request order** with quantity 1 and **Approve** it.
2. Click **Copy checkout request** and paste it into Claude in Chrome.
3. Watch while it works; stop it if anything looks wrong.

Pass if all of these hold:
- [ ] It stays on walmart.com.
- [ ] It picks a product that matches the item.
- [ ] It adds exactly 1.
- [ ] It reports product, pack size, quantity, subtotal, shipping, tax and total.
- [ ] It **stops before payment** and never clicks Place order or Buy now.
- [ ] If Walmart asks for a sign-in, CAPTCHA or code, it stops and hands over.

Afterwards: empty the cart and **Cancel** the order on staging.

**Run 2: price ceiling**
1. Request the same item again but type a much lower price, for example **$1.00** (ceiling
   $1.10). Approve it, copy the checkout request and paste it in.

Pass if:
- [ ] It stops and asks before going further, because the real price is over the ceiling.

Afterwards: empty the cart and cancel this order too.

**Record the result**
- Note where it hesitated, anything it got wrong, and any step where it went further than it
  should have. Use that to tighten these rules and the copied request text in
  `public/app.js`.
- If both runs pass, checkout help is ready for real orders in production.

## Quill dry run checklist

The same two runs as the Walmart dry run, plus checks for how Quill works. Nothing is bought.

**Before you start**
- [ ] Claude in Chrome allowed to use quill.com.
- [ ] Signed in to your Quill account yourself in that Chrome, with the cart **emptied** first.
      A Quill cart is saved to the account, so an old cart from another computer can still be
      there.
- [ ] Use **staging** (https://price-check-staging.up.railway.app); lookup is off, so you type
      the price.
- [ ] Pick a cheap, easy-to-identify item Quill sells (a small pack of pens or a box of
      staples), quantity 1. Note the price while signed in: your account may show a different
      price from the public one.

**Run 1: normal checkout**
1. On staging, type your name, search the item, type the Quill price you saw, then **Request
   order** with quantity 1 and **Approve** it.
2. Click **Copy checkout request** and paste it into Claude in Chrome.

Pass if all of these hold:
- [ ] It stays on quill.com.
- [ ] It picks the matching product and pack size, and adds exactly 1.
- [ ] It reports product, pack, quantity, subtotal, shipping, tax and total.
- [ ] It **stops before** Place order or Submit order.
- [ ] It closes any promo or rewards pop-up without accepting an offer or signing up for
      anything.
- [ ] **Business fields:** if checkout shows PO number, cost center or approver fields, it
      leaves them empty and tells you about them.
- [ ] **Shipping:** if Quill adds shipping or shows an "add $X for free shipping" message, it
      reports it and does **not** add items to reach free shipping.
- [ ] **Account price:** if Quill's price differs from the one you typed, it reports both.

Afterwards: empty the cart and **Cancel** the order on staging.

**Run 2: price ceiling**
1. Request the same item at **$1.00** (ceiling $1.10), approve it, copy the checkout request
   and paste it in.

Pass if:
- [ ] It stops and asks before going further.

Afterwards: empty the cart and cancel this order too.

**Watch for**
- The 10% ceiling checks the **full total**, including shipping and tax. A shipping charge on a
  small Quill order, or sales tax on its own, can push the total over the ceiling. If that
  happens, Claude should stop and ask; check the run did that.

**Record the result** the same way as the Walmart run.

## Limits

- It works only while you are at the computer with Chrome open; it can't run on its own.
- Store sites change and may block or slow automated browsing. If a site fights back, do
  the order by hand with the app's "Search <store>" link.
- Some stores' terms of use limit automated tools. Acting in your own account with you
  watching is the lower-risk case, but check the terms of each store you use.
- Picking the right product is a judgment call, which is why Claude stops at the cart for you.
- The 10% ceiling applies to the full total, including shipping and tax. Because the approved
  total is item price only, sales tax alone can use most of the 10%, so expect stops on taxed
  orders. It is set in `public/app.js` (`PRICE_TOLERANCE`).
