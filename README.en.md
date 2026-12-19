# Cost Recipe Book

[Русский](README.md) · English

A local recipe-cost notebook for a small bakery. Record dated pack prices, calculate batch and portion costs, reuse components in other recipes, and see which prices are missing. The app does not fetch prices, place orders, or issue invoices.

## Run locally

Install Python 3 if it is not already available. On Linux or macOS, from the extracted folder:

```sh
sh ./run.sh
```

Open the printed `http://127.0.0.1:…` address in a browser on the same computer. Stop the app with Ctrl+C. Do not expose the port to the internet. No account, payment system, or extra Python packages are needed. The default workspace is under `~/.local/share/cost-recipe-book/` on Linux (`$XDG_DATA_HOME/cost-recipe-book/` if set), or `~/Library/Application Support/Cost Recipe Book/` on macOS.

## Calculate a recipe

1. Add ingredients and choose their measurement types. Grams convert to kilograms and milliliters convert to liters. The app does not assume a density or convert grams to milliliters.
2. Record the date, pack size, and price. A calculation uses the latest saved price effective on or before that date. Add a new dated entry to retain the old price. Choose one currency before entering the first price; the app does not convert currencies.
3. Build a recipe with a batch yield, usable quantities, and losses. If you need 190 ml after 5% loss, the purchased quantity is `190 ÷ 0.95 = 200 ml`. For a subrecipe, use the units of its yield.
4. Choose a date and a portion size. You can compare two sizes on the same date. If any price is missing, the total remains unknown. An explicitly recorded `0.00` is not a missing price.

The app calculates exact values first and then rounds to two currency decimals. Displayed line amounts and the overall total are rounded separately, so the sum of displayed lines can differ from the displayed total.

## Try a fictional bakery

[Paper bakery example](examples/paper-bakery.md): 200 g flour from a `1 kg` pack at `120.00`, and 190 ml usable cream after 5% loss. Open a separate copy of the [included demo](examples/paper-bakery-demo-backup.json):

```sh
mkdir -p "$HOME/Cost Recipe Book Examples"
python3 -B server.py inspect-backup examples/paper-bakery-demo-backup.json
python3 -B server.py restore-backup examples/paper-bakery-demo-backup.json --db "$HOME/Cost Recipe Book Examples/Bakery demo.json"
python3 -B server.py --db "$HOME/Cost Recipe Book Examples/Bakery demo.json" --port 0
```

If the demo file already exists, choose another name and use it in both of the last two commands. The app is in Russian; date pickers follow your browser locale. Under **Расчёт по дате** (Date-based cost), select **Сливочная основа** (Cream base), set **Дата цен** (Price date) to `2026-10-14` and **Нужное количество** (Quantity) to `4`, with **порц.** (servings) as the unit. Turn on **Сравнить с другим количеством** (Compare quantities) and set the comparison quantity to `1`. Click **Рассчитать себестоимость** (Calculate cost). The batch costs **74.00** and one serving costs **18.50**. On `2026-10-15`, the same batch costs **80.00**. A serving of **Мини-тарт** (Mini tart) uses half a serving of the base and costs **9.25** on the first date. The **Какао-тест** (Cocoa test) has no total because there is no cocoa price.

| In English | Control in the interface |
| --- | --- |
| Add an ingredient | Добавить ингредиент → Сохранить ингредиент |
| Add or view pack prices | Цены → Записать цену / История цен |
| Create a recipe | Добавить рецепт → Добавить строку → Сохранить рецепт |
| Calculate and download | Рассчитать себестоимость → Скачать расчёт CSV |
| Download a workspace backup | Резервная копия и инструкция → Скачать копию JSON |

## Find out why a cost changed

Open **Почему изменилась себестоимость?** (Why did the cost change?). Select the recipe and quantity, set **Ранняя дата цен** (Earlier price date) and **Поздняя дата цен** (Later price date), then click **Сравнить даты цен** (Compare price dates). This prices **the same current saved recipe** at both dates. It does not reconstruct an older ingredient list or yield. If you edit the recipe, both calculated dates use the updated recipe.

Compare `2026-10-14` and `2026-10-15` for four servings of Cream base. The total is **74.00 → 80.00 (+6.00)**. Only flour changed, from `24.00` to `30.00`; cream remained `50.00`. One Mini tart goes from **9.25 → 10.00 (+0.75)**, and the report shows the raw ingredient costs inside its subrecipe. The difference is computed before rounding, so it can differ by one smallest currency unit from subtracting the displayed totals. If a date lacks a price, the recipe's overall difference is unknown, not zero. Use **Скачать сравнение CSV** (Download comparison CSV) if needed. The report does not write to the workbook.

## Try a hypothetical pack price

Open **Что изменит пробная цена?** (What would a test price change?). Select the recipe, date, quantity, and one **Ингредиент в составе** (Ingredient in the recipe). Enter the pack size and proposed price, then click **Проверить пробную цену** (Check test price). The app compares recorded costs with a calculation that replaces only that price. It does not record a new price or contact a supplier.

Try four servings of Cream base on `2026-10-15`. Set flour to `1 kg` at `180.00` instead of the recorded `150.00`. The flour contribution rises from `30.00` to `36.00`, and the total goes from **80.00 to 86.00 (+6.00)**. If a trial price fills the only missing price, the proposed total may become known, but the original total and the difference remain unknown. The report keeps the recorded and proposed prices separate.

## Prepare several recipes together

Open **План заготовок** (Prep plan), set a single price date, and click **Добавить рецепт в план** (Add recipe to plan) for each dish. Choose up to eight distinct saved recipes. To make more of a dish, adjust its quantity in the same row. Click **Рассчитать план** (Calculate plan). The plan combines raw ingredients from all recipes and subrecipes after accounting for loss. The overall total is rounded after exact amounts are added, separately from displayed rows.

On `2026-10-15`, choose four servings of Cream base and one Mini tart. Together they use **225 g flour** and **225 ml cream**, costing **90.00**. Adding Cocoa test still lists the **5 g cocoa**, but the total becomes unknown. **Скачать план CSV** (Download prep CSV) exports only this plan. This is ingredient usage, not a count of packs to buy: there is no inventory tracking, stock deduction, or ordering.

## Import several dated prices from CSV

Open **Импорт истории цен** (Import price history) and download the empty template. Choose a saved ingredient under **Ингредиент из книги** (Ingredient in the workbook) and take its **ID для CSV** (CSV ID). A name is not an ID, and the CSV does not create ingredients. Use comma-separated UTF-8 with this header in this order:

```csv
ingredientId,effectiveDate,packQuantity,packUnit,amount
```

Keep the file or pasted text to 250 data rows and 256 KiB. Use dates like `YYYY-MM-DD` and a compatible pack unit: `g`, `kg`, `ml`, `l`, or `pc`. The amount is the price of the whole pack in the workspace currency; the examples use a decimal point.

Load the file or paste the text in **Черновик CSV** (CSV draft). Click **Проверить CSV** (Check CSV) to review without writing. Exact repeats are skipped, whether the price is already in the workbook or appears twice in the CSV. The entire batch is blocked by a price that conflicts with a saved one, two different prices for the same ingredient and date in the CSV, or any invalid row. Click **Добавить проверенные цены** (Add checked prices) separately to save. If the save response is lost or another tab updates the workbook, recheck the same draft first. The app does not retry the write automatically.

On a separate demo copy, the [sample CSV](examples/paper-bakery-price-import.csv) previews **two new prices and one exact match**. After recording them, Cream base costs **84.00** on `2026-10-20` and still **80.00** on `2026-10-15`. The [conflicting sample](examples/paper-bakery-price-import-conflict.csv) adds nothing. The sample IDs belong only to the included fictional workbook.

## Files

- **Report CSV** holds the single-date calculation, the separate comparison across dates, or the prep plan. It is not a price-import format or a backup. Names and totals may still be sensitive.
- **JSON** (Download JSON copy) holds recipes, ingredients, and the complete price history. It is not encrypted. Keep it private and do not commit a working copy to Git. To restore your own backup, reuse the demo commands with the downloaded JSON and a new destination in an existing folder. Restore does not merge or replace your current workbook.

## Verification

```sh
python3 -B -m unittest discover -s tests -p 'test_*.py' -v
python3 -B scripts/operator_bakery_check.py
python3 -B scripts/operator_bakery_history_check.py
python3 -B scripts/operator_bakery_scenario_check.py
python3 -B scripts/operator_bakery_prep_check.py
python3 -B scripts/operator_bakery_import_check.py
```

Verified on Linux using Python 3.12 and 3.13 and in Chromium. Native macOS runtime was not checked. Native Windows is unsupported because the workbook uses POSIX file locking.
