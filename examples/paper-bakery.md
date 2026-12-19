# Бумажная пекарня / Paper bakery

Это вымышленное меню с учебными ценами в рублях. Поставщиков и покупок нет. / This is a fictional menu with sample prices in rubles. There are no suppliers or purchases.

| Ингредиент / Ingredient | Дата действия / Effective date | Упаковка / Pack | Цена / Price |
| --- | --- | --- | --- |
| Мука / Flour | `2026-10-01` | `1 kg` | `120.00` |
| Мука / Flour | `2026-10-15` | `1 kg` | `150.00` |
| Сливки / Cream | `2026-10-01` | `1 l` | `250.00` |
| Какао / Cocoa | — | — | — |

## Сливочная основа / Cream base

| Строка / Line | Чистое количество / Net | Потери / Loss | Закупочное количество / Gross |
| --- | --- | --- | --- |
| Мука / Flour | `200 g` | `0%` | `200 g` |
| Сливки / Cream | `190 ml` | `5%` | `200 ml` |

Выход партии: **4 порции**. Для сливок расчёт идёт от чистого количества: `190 ÷ (1 − 0.05) = 200 ml`, а не `190 × 1.05`. / Batch yield: **4 servings**. The cream calculation starts from the usable amount: `190 ÷ (1 − 0.05) = 200 ml`, not `190 × 1.05`.

На `2026-10-14` мука стоит `24.00`, сливки `50.00`, вся партия **74.00**, одна порция **18.50**. С `2026-10-15` мука этой партии стоит `30.00`, сливки по-прежнему `50.00`, партия **80.00**, порция **20.00**. Поздняя цена не заменяет старую. / On `2026-10-14`, flour costs `24.00`, cream `50.00`, the batch **74.00**, and one serving **18.50**. As of `2026-10-15`, the batch's flour costs `30.00`, cream still costs `50.00`, and the totals are **80.00** per batch and **20.00** per serving. The later price does not erase the old one.

## Мини-тарт / Mini tart

Выход: 1 порция. В рецепте только половина порции «Сливочной основы», то есть `0.5 serving`, без дополнительных потерь. Стоимость **9.25** на `2026-10-14` и **10.00** на `2026-10-15`. / Yield: 1 serving. The recipe uses only `0.5 serving` of Cream base, with no additional loss. It costs **9.25** on `2026-10-14` and **10.00** on `2026-10-15`.

Для контроля откройте «Какао-тест» на ту же дату. Какао без записи о цене означает, что весь итог неизвестен, а не бесплатен. / As a check, open Cocoa test on the same date. An unpriced cocoa ingredient leaves the total unknown, not free.

Кнопка «Сравнить даты цен» объясняет разницу на тех же количествах: для основы мука добавила `6.00`, сливки `0.00`; для мини-тарта мука добавила `0.75`, сливки `0.00`. При расчёте всегда берётся один текущий состав, а не прежняя версия рецепта. / The price-date comparison explains the difference at the same quantities: flour adds `6.00` to the base batch and `0.75` to the Mini tart; cream contributes `0.00` to either difference. Both dates use the same current recipe, not an earlier version.

У «Сливочной основы» на `2026-10-15` попробуйте цену муки `180.00` за `1 kg`: записанный итог `80.00`, пробный `86.00`. История цены `150.00` не изменится. В «Какао-тесте» пробная цена `2.00` за `100 g` какао даст расчёт `10.10`, но исходный итог и разница неизвестны. / For Cream base on `2026-10-15`, try flour at `180.00` per `1 kg`: the recorded total is `80.00` and the proposed one is `86.00`. The `150.00` record remains. For Cocoa test, try `2.00` per `100 g` cocoa for a proposed total of `10.10`; the recorded total and difference remain unknown.

На ту же дату составьте план из четырёх порций основы и одного мини-тарта. Вместе они используют `200 + 25 = 225 г` муки и `200 + 25 = 225 мл` сливок. Расход стоит `80.00 + 10.00 = 90.00`. С добавлением «Какао-теста» сырьё всё равно можно посчитать, но не полный итог. / On the same date, make a prep plan for four servings of Cream base and one Mini tart. They use `200 + 25 = 225 g` flour and `200 + 25 = 225 ml` cream, costing `80.00 + 10.00 = 90.00`. Adding Cocoa test keeps the raw quantities available but makes the full cost unknown.

На **отдельной копии** проверьте [CSV с новыми ценами](paper-bakery-price-import.csv): одна старая запись муки совпадает, две цены начнут действовать `2026-10-20`. После явного добавления расчёт на эту дату составит `84.00`, а повторная проверка не предложит новых строк. [Пример с конфликтом](paper-bakery-price-import-conflict.csv) меняет уже записанную цену; программа откажется добавлять и её, и вторую строку. / On a **separate copy**, preview the [new-price CSV](paper-bakery-price-import.csv): one existing flour entry matches exactly and two prices take effect `2026-10-20`. Explicitly apply them for a total of `84.00` on that date. A new preview of the same CSV finds nothing to add. The [conflict example](paper-bakery-price-import-conflict.csv) attempts to change an existing price, so neither of its rows is added.
