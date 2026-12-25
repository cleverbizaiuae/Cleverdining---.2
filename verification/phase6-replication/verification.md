# Phase 6 replication verification

The implementation was tested against the Inventory and Recipes contracts and the ordering acceptance scenarios in the Replit handoff. All accounts, restaurants, orders, and payments used for verification were synthetic. The tests used an isolated PostgreSQL database and local application builds.

| Flow | Observed result |
| --- | --- |
| Inventory access | Chrome showed 10 Manager tabs at 1440×900 and 1024×768, and 7 Chef tabs at 1024×768. All three views fit the viewport width. Manager cost fields were absent from Chef responses. |
| Stock administration | A Manager created a category and materials, saved a purchase as a draft, received it, and recorded stock use. The history reflected the movement. PostgreSQL tests covered earliest-expiry consumption, count correction, negative stock without negative batches, repeat receiving, and expiry alert transitions. |
| Reports | Chrome opened the stock report and downloaded a CSV containing average usage and suggested reorder quantities. Expiry, Suppliers, Alerts, and Settings opened at tablet width. |
| Recipes | A Chef created a photo recipe, linked 150 g of chicken and 20 ml of oil to a menu item, and verified both links after reload. API tests covered Manager costing, compatible units, restaurant isolation, edit/delete, and preservation of the order snapshot after deletion. |
| Table Service | Kitchen and Bar saw only their own tickets. The Waiter received separate Ready notifications. The 2-portion Kitchen order left stock at 5.0000 kg chicken and 1.0000 l oil through Ready. Mark served produced 4.7000 kg and 0.9600 l. A repeat transition did not deduct again. |
| QR | Chrome exercised a public table scan, a guest session on a second device, a retry after an order response was lost, separate station readiness, cash confirmation, and the Thank You page. In a subsequent Manager session, marking that paid order Delivered reduced chicken by 0.1500 kg and oil by 0.0200 l. |
| KDS regressions | Chrome rechecked desktop, tablet, and mobile layout, retained ticket data offline, recovered on reconnect, opened the ticket by keyboard, and exercised backward confirmation and Undo. |
| Bar access | The Super Admin disabled and re-enabled Bar on the synthetic restaurant. The existing bartender session lost access, and a fresh sign-in recovered the original Cocktail Bar. |
| Automated verification | 72 PostgreSQL tests passed. Both frontend production builds passed. Django reported no pending migration changes. |

## Local screenshots

- [Manager Inventory, desktop](manager-inventory-1440.png)
- [Manager Inventory, tablet](manager-inventory-1024.png)
- [Chef Inventory, tablet](chef-inventory-1024.png)
- [Stock report, tablet](reports-1024.png)

## Decisions and limits

The original product brief leaves the proposed five-tab grouping and a new deduction trigger open. The implementation follows the Replit source behavior documented in the handoff, with 10 Manager tabs, 7 Chef tabs, and stock deduction when an order is served. The local captures verify the implemented screens. The handoff contains no authenticated Inventory or Recipe reference screenshots for pixel comparison. Cash was confirmed locally. Live card settlement, email digest delivery, and an external image-generation provider were outside the verified flows.
