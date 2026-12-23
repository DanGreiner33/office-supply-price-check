# Questions for Quill's business team (ordering Phase 3)

> **On hold since 23 Dec 2026.** The Orders section was taken off the page (pull request #19),
> and Phase 3 builds on it. Kept for reference; the message describes approving orders in our
> own tool, so update it before sending if Orders stays off.

Phase 3 of the ordering agent would send approved orders straight to a store through a
business account connection. Public research (22 Dec 2026) found no documentation that
Quill, Walmart, Target, Costco or Sam's Club offers such a connection, so these questions go
to Quill first. Send them by email or through the account rep, filling in the bracketed parts.

---

**Subject:** Questions about electronic ordering for our Quill business account

Hello,

We buy office supplies from Quill and are looking at connecting our internal ordering tool to
our Quill account. We currently approve orders in our own tool and then place them by hand on
Quill.com. Could you help with these questions?

**Connection options**
1. Do you offer punchout (cXML or OCI) for business customers? If so, which purchasing systems
   do you support (for example Coupa, SAP Ariba or others)?
2. Can you connect to a customer's own custom-built ordering tool, or only to established
   purchasing systems?
3. Do you accept electronic purchase orders by any other method, such as cXML purchase orders,
   EDI or email?
4. Is there an API for placing orders, checking order status or getting invoices?

**Account requirements**
5. What type of account is needed, and is there a minimum annual spend or order volume?
6. Are there setup fees or ongoing costs for any of these options?
7. Can orders be billed to the account on invoice terms (for example net 30) instead of a card?
8. Is there a test environment, and test credentials, for trying the connection before going live?

**Controls and terms**
9. Can the account itself enforce approval rules or spending limits per user or per order?
10. What are the terms of use for automated or system-placed orders, and can you send us the
    agreement to review?
11. How long does setup usually take, and who would be our technical contact?

Our current volume is roughly [number of orders / dollars per month], mostly [types of items,
e.g. paper, toner, cleaning supplies].

Thank you,
[Your name]
[Company name]
[Quill account number]
[Phone / email]

---

## What the answers would mean

- **Yes to 2, or yes to 3 or 4:** Phase 3 could be built directly, starting with Quill's test
  environment.
- **Yes to 1, but only through Coupa, Ariba or similar:** Phase 3 would need one of those paid
  products; questions 6 and 9 decide whether it's worth it.
- **Yes to 9:** Quill's own account controls may be enough, together with the app's Phase 1
  and 2.
- **No to all:** Phases 1 and 2 stay the ordering process.

Never put Quill credentials in chat, git or the page; any would go only into Railway, entered
by the account owner.
