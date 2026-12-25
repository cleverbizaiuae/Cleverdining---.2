# Phase 8 acceptance report

The local implementation was checked against the Phase 8 Replit checklist and the original Clever Dining product brief. Verification used Google Chrome 159 and a fresh PostgreSQL database, `cleverdining_phase8`, with synthetic accounts, restaurants, orders, and payments. The Replit archive’s 188 checksums and 24 JSON files passed integrity checks.

## Acceptance results

| Scenario | Result and evidence |
| --- | --- |
| SA-01 | Super Admin registration defaulted to Bar Off. Turning it on showed the default label “Bar” and required a label before saving. Registration returned 201. The label reloaded and remained saved after turning Bar Off with a 200 response. [Tablet capture](screenshots/super-admin-bar-1024.png) |
| SA-02 | In Chrome, the existing bartender lost access when Bar was turned off and recovered the original station after it was restored. The PostgreSQL integration test also verified the open-ticket 409 guard, retained catalog row, Kitchen fallback and restore. |
| MENU-01 | The Table Service Manager dashboard opened at its documented URL. Food was selected initially and after reload. Switching to Bar showed the stored Bar rows. [Food](screenshots/ts-menu-food-1440.png) · [Bar](screenshots/ts-menu-bar-1024.png) |
| MENU-02 | Chrome created and edited Kitchen and Bar items. Creates returned 201 and edits returned 200, with station, price and availability persisted. The Bar modifier price and food image upload succeeded, and the Availability control remained reachable with a photo loaded. [Tablet editor](screenshots/ts-menu-item-form-1024.png) |
| MENU-03 | The QR Manager dashboard opened at its documented URL. The existing QR editor saved Kitchen and Bar items with 201 and edited them with 200. The stored category/station classification survived reload. [Tablet editor](screenshots/qr-menu-item-form-1024.png) |
| ORD-01 | The Kitchen send created one ticket containing the food lines, notes and allergies. The Chef saw it and the integration test confirmed one persisted order before sending the Bar leg. |
| ORD-02 | The Bar send persisted its own ticket and Double option. The Bartender saw only Bar lines, and the integration test checked the quoted price and persisted station. |
| ORD-03 | Three rounds on the same synthetic table produced three delivered Kitchen tickets and three delivered Bar tickets. Each pair shared its own group ID. The Manager’s Table Service Order List showed both station tickets. [Manager Order List](screenshots/ts-manager-order-list-1440.png) |
| ORD-04 | The PostgreSQL integration test served a Bar-classified line through Kitchen with Bar disabled, then verified that re-enabling Bar retained the original catalog classification. |
| KDS-01 | Chrome verified isolated Chef and Bartender views, responsive layouts, offline recovery, keyboard detail, backward confirmation and Undo. Server tests rejected cross-station status and detail requests. [Kitchen](screenshots/kds-kitchen-1440.png) · [Bar](screenshots/kds-bar-1024.png) |
| READY-01 | Kitchen Ready surfaced in the Waiter bell in about 2 seconds in the measured run. Bar stayed Preparing. Refresh retained the read state, and serving cleared the Kitchen alert. [Waiter notification](screenshots/waiter-notifications-1440.png) |
| READY-02 | The Bar Ready alert identified the correct table and station. Serving resolved it. Integration tests checked the audited transition, repeat requests, assigned-table scope and group status. |
| QR-01 | Chrome resolved the table link on phone and desktop, replayed a lost order response, verified separate station tickets, confirmed cash and reached Thank You. The dashboard then moved the paid order to Delivered. [Phone menu](screenshots/guest-menu-390.png) · [Tablet cart](screenshots/guest-cart-1024.png) |
| QR-02 | Browser and integration checks covered a second device, canonical table readback, invalid QR context, restaurant isolation and the staff-only gate. Another browser session at the same table received its own visit context. |
| INV-01 | Chrome captured all 10 Manager tabs and all 7 Chef tabs at both widths, for 34 states. No page overflow occurred. Inventory opened on Overview after reload. [Measurements](inventory-measurements.json) · [Manager history](screenshots/manager-1440-stock-history.png) · [Chef materials](screenshots/chef-1024-materials.png) |
| INV-02 | Chrome completed a draft purchase, receipt and stock use, then checked history. PostgreSQL tests covered waste, earliest-expiry consumption, duplicate-receipt rejection and Manager-only cost visibility. |
| INV-03 | PostgreSQL tests observed Low Stock and Expired alerts, an Out of Stock transition after writing off expired material, and alert resolution after restocking. They also checked the alert timestamp and Chef settings access. |
| REC-01 | Chrome created, reloaded, edited and deleted a recipe and captured 46 states across the five Recipe surfaces. Manager costs and margins were visible. Integration tests confirmed Waiter denial and recipe audit records. [Manager detail](screenshots/ts-manager-1024-detail.png) · [Chef KDS Recipes](screenshots/ts-chef-kds-1440-list.png) |
| REC-02 | Chicken and oil material links survived reload. Valid compatible units saved successfully. The integration suite checked invalid units and restaurant ownership. |
| STOCK-01 | Send, Ready and payment left balances unchanged in the integration tests. Served deducted the snapshotted quantities once. The two-portion Chrome order reduced chicken from 5.0000 to 4.7000 kg and oil from 1.0000 to 0.9600 l after a later recipe edit. |
| STOCK-02 | PostgreSQL tests covered an unresolved recipe, a shortage, cancellation before Served, refund followed by an explicit return, and a waste disposition with no stock restoration. Chrome showed the deducted and unresolved summaries in Stock history. |

[PostgreSQL readback with synthetic IDs](postgres-readback.json)

## Checks and limits

- Both frontend production builds and focused ESLint checks passed. All migrations applied to the disposable database. Django reported no pending model changes, and `git diff --check` passed.
- The 77 dining regression tests passed. A wider PostgreSQL run passed 102 tests with two Upsell test classes excluded. The complete 151-test run had 2 assertion failures and 37 database-connection errors in those Upsell classes.
- Phase 8 adds the documented Manager portal routes and directs the Table Service Order List to the staff ticket workspace. It also makes the saved-photo editor scroll independently from its header and save controls. Existing Manager URLs still open.
- The Replit handoff’s screenshots cover public login. The local captures document the implemented layouts at 1440×900 and 1024×768, with additional QR and KDS checks at 390 px. Authenticated pixel parity and live card settlement were outside the verified evidence.
- The brief leaves deduction timing and Inventory tab consolidation open. The implementation uses Served and keeps 10 Manager tabs and 7 Chef tabs.
