# Checkout helper (ordering Phase 2)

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
  offers a substitute, or if the item subtotal is more than 10% above the approved total.
- If the cart already has other items, say so before changing anything.

## Limits

- It works only while you are at the computer with Chrome open; it can't run on its own.
- Store sites change and may block or slow automated browsing. If a site fights back, do
  the order by hand with the app's "Search <store>" link.
- Some stores' terms of use limit automated tools. Acting in your own account with you
  watching is the lower-risk case, but check the terms of each store you use.
- Picking the right product is a judgment call, which is why Claude stops at the cart for you.
- The 10% ceiling is set in `public/app.js` (`PRICE_TOLERANCE`).
