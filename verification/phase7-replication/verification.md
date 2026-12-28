# Phase 7 Recipes and stock verification

The Phase 7 Replit handoff was tested with synthetic staff, recipes, and orders in local Chrome and an isolated PostgreSQL database.

| Flow | Observed result |
| --- | --- |
| Recipe access and layouts | Chrome opened the Manager and Chef recipe pages for Table Service and QR, plus the Chef’s embedded KDS Recipes view. It captured 46 screen states at 1440×900 and 1024×768 and found no horizontal page overflow. Manager screens displayed cost and margin. Chef screens omitted both. |
| Recipe editing and audit | A Chef uploaded a photo, linked a menu item and two materials, saved the recipe, and reloaded it. A Manager edited and deleted it. PostgreSQL retained the create, update, and delete audit entries. API tests covered validation, restaurant boundaries, and legacy ingredients without a material link. |
| Table Service deduction | Sending two portions captured 150 g of chicken and 20 ml of oil per portion. The Manager changed the recipe to 200 g after send. Stock remained at 5.0000 kg and 1.0000 l through Ready. At Served, PostgreSQL recorded two usage movements and stock reached 4.7000 kg of chicken and 0.9600 l of oil. The separately served Bar ticket had no linked recipe and appeared as unresolved in Stock history. |
| QR and exceptions | PostgreSQL integration tests covered QR Ready, cash confirmation, delivery, explicit refund disposition, and repeat delivery. The suite also verified pre-service cancellation, insufficient stock, recipes disabled at send, archived material referenced by an older order, and rollback when a previously valid material could no longer be found. |
| Upgrade and checks | The migration backfilled five order summaries from six historical item deductions in a copy of the Phase 6 fixture. All 77 backend tests passed. The dashboard production build, focused ESLint checks, migration check, and `git diff --check` passed. |

## Local captures

- [Chef’s embedded KDS Recipes view at 1440×900](./ts-chef-kds-1440-list.png)
- [Table Service Manager recipe detail at 1024×768](./ts-manager-1024-detail.png)
- [Table Service Manager recipe editor at 1440×900](./ts-manager-1440-edit.png)
- [QR Manager delete confirmation at 1024×768](./qr-manager-1024-delete.png)
- [QR Chef recipe library at 1440×900](./qr-chef-1440-list.png)

The handoff leaves a future production trigger open. Phase 7 uses the documented Served trigger. When multiple recipes link to the same menu item, this implementation consistently uses the earliest recipe. It keeps the restaurant’s configured currency and the existing four-decimal quantity precision. The Replit export includes login captures and no authenticated Recipe reference images, so visual parity could not be measured against Replit.
