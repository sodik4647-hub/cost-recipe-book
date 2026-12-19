# Cost Recipe Book v1 wire and workspace

All data stays in one local workspace JSON. The HTTP service binds `127.0.0.1` only. No supplier accounts, real prices, ordering, payments, network fetch, FX, tax or promotions. HTTP JSON uses UTF-8. Mutation bodies and JSON reports are bounded to 1 MiB request, backups to 2 MiB. Client uses the printed service URL, no credentials. All examples are fictitious.

## Stored state

```text
{schema:1,revision,currency,
 ingredients:[{id,name,dimension,prices:[{effectiveDate,packQuantity,packUnit,amount}]}],
 recipes:[{id,name,yieldQuantity,yieldUnit,items:[{kind,refId,quantity,unit,lossPct}]}]}
```

Revision is a nonnegative safe integer, initial 0. IDs are stable 32 lowercase hex. Currency starts RUB; allowed RUB, USD, EUR, GBP with two reporting decimals. Currency may change only before any price history is recorded. No FX. Dates are real ISO calendar days in 2000–2099. Decimal values must be strings with a leading digit and decimal dot or comma if fractional. Quantity is positive ≤1,000,000 with up to 3 fractional digits. Recorded amount is ≥0, ≤10,000,000 with up to 2. Zero makes an explicit zero price; absent recorded price is unknown. Loss is ≥0, ≤99.99 with up to 2 fractional digits. Canonical decimal uses dot; quantities/loss omit redundant trailing fractional zeros; stored money has two decimals.

Ingredient dimensions `mass` (g/kg), `volume` (ml/l), `count` (pc) never cross. Recipe yields and target units may use those five units or `serving`, a separate dimension. Subrecipe line uses a unit compatible with its referenced yield. Item kind `ingredient|recipe`. Catalog maximum 120 ingredients, 80 recipes, 20 lines per recipe, DAG depth 10, 100 recorded dates per ingredient and 4,000 prices total; no circular or orphan reference. Individual name limit enforced by the data reducer. No destructive catalog deletion in v1. Previous dated prices cannot be overwritten.

## Local HTTP

- `GET /api/state` returns the full `{schema,revision,currency,ingredients,recipes}`.
- `PATCH /api/settings` `{revision,currency}` sets currency before price history. A same-currency no-op stays permitted afterward.
- `POST /api/ingredients` `{revision,name,dimension}` creates an ingredient. `PATCH /api/ingredients` `{revision,id,name}` renames it without changing dimension or prices.
- `POST /api/prices` `{revision,ingredientId,effectiveDate,packQuantity,packUnit,amount}` adds a historical pack record. At the fresh revision, the same normalized values for a date are a no-op; different content for an already recorded date is 409 `price_conflict`, not an overwrite. Unique backdated prices are allowed, with latest date on/before chosen day used for quote.
- `POST /api/recipes` `{revision,name,yieldQuantity,yieldUnit,items}` creates a recipe. `PATCH /api/recipes` exact same fields plus `id` revises it (without rewriting any ingredient price). A rejected cycle, dimension mismatch, bound or orphan attempt makes no change.
- Successful writes and no-ops both return the full authoritative workspace; durable actual change increments revision exactly once. Stale mutation or report returns 409 `{error:'stale',message}`, no attachment or write. Invalid/wrong shape/data is 400 `{error:'invalid',message}`; errors never echo raw payload values.
- `GET /api/backup` downloads `cost-recipe-workspace.json` without writes; it contains the local catalog and own pricing history, so share only if intended. No restore HTTP API; use explicit offline CLI.

## Read-only costing and CSV

`POST /api/quote` accepts exact required `{revision,recipeId,date,quantity,unit}` with optional `compare:{quantity,unit}` and `format:'json'|'csv'` (defaults JSON). Comparison uses the same recipe/date/currency/price history as the main target with a second explicit quantity and compatible unit. Neither view changes the recipe, history or workspace. CSV attachment `cost-recipe-quote.csv`; when a comparison was explicitly requested it includes distinct labeled rows for that comparison. Unknown money remains empty/explicitly unknown in the CSV, never zero. No CSV import or external transfer.

```text
{revision,quote,comparison:null|quote}
quote={recipeId,recipeName,currency,date,yieldQuantity,yieldUnit,targetQuantity,targetUnit,
 batchCost,unitCost,targetCost,missingIngredients:[{id,name}],
 rows:[{kind,refId,name,quantity,unit,lossPct,grossQuantity,grossApproximate,
        price:null|{effectiveDate,packQuantity,packUnit,amount},batchCost,targetCost,missingIngredients}]}
```

Costs are decimal text (two places) or null where a required historical price is unknown; per-line and overall totals are independently rounded for display after exact calculation (HALF_UP), so displayed rows do not necessarily sum to the separately rounded total. Ingredient gross use is `net / (1 − loss/100)`; subrecipe signals its `kind` and may not have a pack price of its own. Quote explanations list direct lines with authoritative subrecipe cost derived through the validated DAG. No hidden supplier identity.

## Operating and backup CLI

- `python3 -B server.py --db FILE --port 0` prints `Cost Recipe Book: http://127.0.0.1:<port>`; Ctrl+C closes server and releases writer lock. Successful read-only actions do not create an empty JSON workspace; lock sidecar may exist.
- `python3 -B server.py inspect-backup FILE` validates the backup and returns `{schema,revision,currency,ingredientCount,recipeCount,priceCount}` without writing anything.
- `python3 -B server.py restore-backup FILE --db NEW` reads valid local JSON and writes only a new destination in an existing folder; no overwrite, active workspace replacement or merging. The restored file is byte-identical to the accepted backup input; downloads from the app are canonical. Malformed files are refused without modifying either path.

## Two-date price explanation (V2)

`POST /api/quote/history` accepts exactly `{revision,recipeId,fromDate,toDate,quantity,unit}` with optional `format:'json'|'csv'` (default JSON). The real ISO calendar dates lie in 2000–2099 with `fromDate < toDate`. Target quantity/unit follow normal quote rules. Only the current saved recipe, its current subrecipes and yield apply to both dates: this is a price-history comparison, **not** a historical reconstruction of the recipe. Computation aggregates the actual gross ingredient demand over every reachable subrecipe reference, using the same loss rule/matching dimensions as V1. Only the historical pack-price selection differs by date. Comparison is a read at the requested revision, never writes or contacts a provider.

```text
{revision,history:{recipeId,recipeName,currency,fromDate,toDate,yieldQuantity,yieldUnit,
 targetQuantity,targetUnit,fromCost,toCost,delta,fromMissingIngredients:[{id,name}],
 toMissingIngredients:[{id,name}],
 rows:[{id,name,grossQuantity,grossUnit,grossApproximate,status,fromPrice,toPrice,fromCost,toCost,delta}]}}
```

Rows summarize each actual leaf ingredient exactly once. `grossUnit`: g, ml or pc. A nonterminating decimal or a value beyond display precision marks `grossApproximate`, even though arithmetic remains exact. Price is the V1 pack record or null. `status` distinguishes `no_price` (no record at either date), `new_price` (first effective record between dates), `superseded` (a newer dated record replaces the earlier selected one), and `unchanged` (same effective record). Price changes are independent of whether the money delta is zero, e.g. two pack representations at equal unit cost. Prices do not expire on an assumed date. Monetary contribution, total and signed delta are independently calculated from exact values then HALF_UP to cents; subtracting two rounded display values can disagree by one cent with the displayed true delta. Unknown is null, not zero or “last estimated”. An unavailable total on either side makes the overall delta null.

`format:'csv'` explicitly downloads `cost-recipe-price-history.csv` for that same validated recipe/date/target/revision. Summary row (`rowKind:summary`) status `known|unknown`; ingredient rows use `rowKind:ingredient` and the four statuses. Fields: `rowKind,recipe,fromDate,toDate,currency,yieldQuantity,yieldUnit,targetQuantity,targetUnit,ingredient,grossQuantity,grossUnit,grossApproximate,status,fromEffectiveDate,fromPackQuantity,fromPackUnit,fromPackAmount,toEffectiveDate,toPackQuantity,toPackUnit,toPackAmount,fromCost,toCost,delta,fromMissingIngredients,toMissingIngredients`. Unknown money stays blank with status/ingredients, not zero. No IDs, supplier notes or unsupported inference. A stale revision yields 409 with no document/attachment; V1 quote, store schema and backup are unchanged.

## One hypothetical pack price (V3, JSON only)

`POST /api/quote/scenario` accepts exactly `{revision,recipeId,date,quantity,unit,proposal:{ingredientId,packQuantity,packUnit,amount}}`. It uses that same current saved recipe/yield/subrecipes, selected date and quantity in both results. Only the single explicitly supplied proposed pack is substituted, and only for an ingredient actually used through that recipe. Unit dimension, typed positive pack quantity, finite nonnegative two-decimal price, date and revision rules remain unchanged. The price projection is hypothetical: the proposed pack has explicitly **no effective date**, no supplier identity and does not create, edit or duplicate a recorded date or change currency. Neither a CSV format nor any storage/export action exists for this endpoint.

```text
{revision,scenario:{recipeId,recipeName,currency,date,yieldQuantity,yieldUnit,targetQuantity,targetUnit,
 ingredient:{id,name,grossQuantity,grossUnit,grossApproximate},
 recordedPrice:null|{effectiveDate,packQuantity,packUnit,amount},
 proposedPrice:{packQuantity,packUnit,amount},
 recordedContribution,proposedContribution,recordedTotal,proposedTotal,delta,
 recordedMissingIngredients:[{id,name}],proposedMissingIngredients:[{id,name}]}}
```

`grossUnit` is g, ml or pc, aggregating the ingredient's use throughout the current recipe's graph. Monetary contributions, totals and delta use exact arithmetic rounded independently for display, decimal text or null as appropriate. Proposed contribution is always known for the chosen ingredient, as it has an explicit proposed pack price, including zero. If the chosen ingredient has no dated price, the recorded baseline remains unknown; the hypothetical total can become known only when every other required historical price is available. If either total is unknown, delta is null. A valid stale revision gives 409, no projection or write. Recalculating or restarting never turns a proposal into recorded data.

## Multi-recipe prep sheet (V4)

`POST /api/quote/prep` accepts exact `{revision,date,recipes:[{recipeId,quantity,unit}]}` and optional `format:'json'|'csv'` (default JSON). Submit 1–8 **distinct** currently saved recipes in chosen order; duplicate IDs are invalid even with different amounts. Each explicit quantity uses a compatible unit of its own saved yield. One selected valid local price date applies to every recipe. Names/quantity lines are never inferred from an external order. It reads one revision of the book, consolidates only actual used leaf ingredients through all selected recipes and subrecipes, and neither reserves stock nor purchases, requests, messages, or records anything.

```text
{revision,prep:{date,currency,recipeCount,ingredientCount,
 recipes:[{recipeId,recipeName,yieldQuantity,yieldUnit,targetQuantity,targetUnit,targetCost,missingIngredients:[{id,name}]}],
 ingredients:[{id,name,grossQuantity,grossUnit,grossApproximate,
               price:null|{effectiveDate,packQuantity,packUnit,amount},cost}],
 total,missingIngredients:[{id,name}]}}
```

Only selected recipes are in `recipes`, each with the actual explicit target. The aggregate ingredient list has one row per used ingredient with exact gross demand across the whole batch represented in g, ml or pc (`grossApproximate` flags finite display rounding). Applicable latest dated packs are selected at the single requested day. The batch `total`, each recipe `targetCost` and each ingredient `cost` are calculated exactly prior to individual HALF_UP currency display; sums of independently rounded visible rows can differ from the separately rounded batch. Unknown price makes its ingredient and dependent totals null, not zero; known ingredient/recipe rows are still shown. The gross list remains usable even with missing price, and never reflects stock on hand, purchase quantities or packs to buy.

Explicit `format:'csv'` uses the same revision and selected scope, same generated quantities/costs, attachment `cost-recipe-prep.csv`. Headers `rowKind,date,currency,recipe,targetQuantity,targetUnit,ingredient,grossQuantity,grossUnit,grossApproximate,effectiveDate,packQuantity,packUnit,packAmount,cost,status,missingIngredients`. Rows `summary|recipe|ingredient`, status `known|unknown`; unknown numeric values blank with status/ingredients. No internal recipe/ingredient IDs, notes, external data or writes. A stale revision yields 409 with no attachment.

## Preview and atomically import dated prices from local CSV (V5)

Only already-known immutable ingredient IDs are accepted; the interface shows the exact header and a convenient read-only ID/name map, so inspecting or editing a raw backup is unnecessary. Use a standard comma CSV in UTF-8 (optional single BOM), LF or CRLF, configured limits 256 KiB and 250 data rows. Header case and ordering must be exactly `ingredientId,effectiveDate,packQuantity,packUnit,amount`. Strict existing price validation and dimensions apply, including explicit zero price; currency always comes from the current workspace and is not an import field. No supplier data, provider calls, ordering, new ingredient identities or name changes.

1. `POST /api/prices/import/preview` exact `{revision,csv}` returns `{revision,preview}`. Preview includes `{total,newCount,duplicateCount,conflictCount,invalidCount,canApply,errors:[string],rows:[{rowNumber,ingredientId,ingredientName,record,status,message}],token}`. Row numbers are physical starting lines (header 1). Known ingredient ID/name and normalized record are returned where available; unknown/bad fields are not echoed. Malformed CSV/header/byte/row cap returns 400. Structurally readable rows can be `new`, `duplicate`, `conflict`, `invalid`. Same date and same canonical pack is an exact duplicate; a changed existing date conflicts. Equally normalized repeated rows within new CSV produce one new record and duplicates, but conflicting different proposed packs for the same new key do not select a winner. Existing caps of 100 distinct dates per ingredient and 4,000 prices per book are checked against the entire planned import. No file write before confirmation.
2. Only a conflict-free, wholly valid preview with at least one new record has `canApply:true` and a preview token. All-duplicate files have `canApply:false` and no token because every dated price is already present. Explicit `POST /api/prices/import` exact `{revision,csv,token}` atomically appends all distinct admissible new records and never rewrites older dates, returning `{revision,state,report:{inserted,duplicates}}`; unchanged exact duplicate records add no write. Any changed data, invalid or conflicting file, failed cap or expired token refuses the entire change; no partial apply. The token binds exact untrimmed text, current revision and the running instance, no re-use after a change or service restart. A stale revision yields 409 `stale`; changed/invalid/foreign token with current revision gives 409 `preflight`.

If the response to an apply is lost, read the current state and preview the *same* CSV again. When every row is already identical, the browser can say the dated prices are present without sending another apply. If new or conflicting records remain, review explicitly before any apply. Neither application nor test sends data outside this machine. The backup schema is unchanged; imported records are the same canonical price entries as explicit individual edits, and no raw CSV or tokens are stored in backups.
