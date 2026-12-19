"""Independent shipping gate through the real stdlib subprocess and private disk."""
from __future__ import annotations

import csv
from fractions import Fraction
import io
import json
from pathlib import Path
import random

from crb_acceptance import BookCase, RunningBook

QUOTE = '/api/quote'
SCALE = {'g': 1, 'kg': 1000, 'ml': 1, 'l': 1000, 'pc': 1, 'serving': 1}


def cents(number: Fraction) -> str:
    """Independent half-up rounding to two places, without Decimal context or floats."""
    numerator = 100 * number.numerator
    whole, remaining = divmod(numerator, number.denominator)
    whole += 2 * remaining >= number.denominator
    return f'{whole // 100}.{whole % 100:02d}'


def line(kind, item, qty, unit, loss='0'):
    return {'kind': kind, 'refId': item['id'], 'quantity': str(qty), 'unit': unit, 'lossPct': str(loss)}


class CostAcceptance(BookCase):
    def ingredient(self, name, dimension):
        state = self.change('POST', '/api/ingredients', name=name, dimension=dimension)
        return next(x for x in state['ingredients'] if x['name'] == name)

    def price(self, row, day, size, unit, amount):
        return self.change('POST', '/api/prices', ingredientId=row['id'], effectiveDate=day,
                           packQuantity=str(size), packUnit=unit, amount=str(amount))

    def recipe(self, name, size, unit, lines):
        state = self.change('POST', '/api/recipes', name=name, yieldQuantity=str(size),
                            yieldUnit=unit, items=lines)
        return next(x for x in state['recipes'] if x['name'] == name)

    def report(self, recipe, day, amount, unit, *, comparison=None, revision=None, format=None):
        data = {'revision': self.state()['revision'] if revision is None else revision,
                'recipeId': recipe['id'], 'date': day, 'quantity': str(amount), 'unit': unit}
        if comparison is not None:
            data['compare'] = comparison
        if format is not None:
            data['format'] = format
        return self.book.api('POST', QUOTE, data)

    def report_json(self, *args, **kwargs):
        response = self.report(*args, **kwargs)
        self.assertEqual(response.status, 200, response.body[:350])
        return response.json()

    def demo(self):
        flour = self.ingredient('Мука для тестовой серии', 'mass')
        cream = self.ingredient('Учебные сливки', 'volume')
        # Record the later price first; the rule must depend on date, not append order.
        self.price(flour, '2027-01-05', 1, 'kg', '150.00')
        self.price(flour, '2026-12-01', 1000, 'g', '120.00')
        self.price(cream, '2026-12-01', 1, 'l', '250.00')
        base = self.recipe('Базовый слой', 4, 'serving', [
            line('ingredient', flour, '0.200', 'kg'),
            line('ingredient', cream, 190, 'ml', 5)
        ])
        addon = self.recipe('Половина слоя', 1, 'pc', [
            line('recipe', base, '0.5', 'serving')
        ])
        return flour, cream, base, addon

    def test_exact_early_late_and_nested_half_portion_with_loss(self):
        flour, cream, base, addon = self.demo()
        before = self.book.saved()
        first = self.report_json(base, '2027-01-04', 1, 'serving',
                                 comparison={'quantity': '0.5', 'unit': 'serving'})
        self.assertEqual(first['quote']['batchCost'], '74.00')
        self.assertEqual(first['quote']['targetCost'], '18.50')
        self.assertEqual(first['comparison']['targetCost'], '9.25')
        a, b = first['quote']['rows']
        self.assertEqual((a['refId'], a['price']['effectiveDate'], a['batchCost']),
                         (flour['id'], '2026-12-01', '24.00'))
        self.assertEqual((b['refId'], b['batchCost'], Fraction(b['grossQuantity']), b['grossApproximate']),
                         (cream['id'], '50.00', Fraction(200), False))
        later = self.report_json(base, '2027-01-05', '0.5', 'serving')
        self.assertEqual((later['quote']['batchCost'], later['quote']['targetCost']), ('80.00', '10.00'))
        self.assertEqual(later['quote']['rows'][0]['price']['effectiveDate'], '2027-01-05')
        small = self.report_json(addon, '2027-01-04', 1, 'pc')['quote']
        self.assertEqual(small['targetCost'], '9.25')
        self.assertEqual(small['rows'][0]['kind'], 'recipe')
        self.assertEqual(small['rows'][0]['price'], None)
        self.assertIsNone(self.report_json(addon, '2027-01-04', 1, 'pc')['comparison'])
        self.assertEqual(self.book.saved(), before)

    def test_future_or_missing_is_distinct_from_explicit_free_and_propagates(self):
        free = self.ingredient('Бесплатный тестовый ингредиент', 'count')
        absent = self.ingredient('Будущая нулевая цена', 'mass')
        self.price(free, '2027-01-01', 1, 'pc', 0)
        self.price(absent, '2027-01-02', 1, 'kg', '0.00')
        hand = self.recipe('Два источника', 1, 'serving',
                           [line('ingredient', free, 1, 'pc'), line('ingredient', absent, 1, 'g')])
        parent = self.recipe('Повтор состава', 1, 'serving', [
            line('recipe', hand, 1, 'serving'), line('recipe', hand, 1, 'serving')
        ])
        before = self.book.saved()
        incomplete = self.report_json(hand, '2027-01-01', 1, 'serving')['quote']
        self.assertIsNone(incomplete['batchCost'])
        self.assertIsNone(incomplete['targetCost'])
        self.assertEqual([x['id'] for x in incomplete['missingIngredients']], [absent['id']])
        self.assertEqual(incomplete['rows'][0]['batchCost'], '0.00')
        self.assertIsNone(incomplete['rows'][1]['batchCost'])
        unknown = self.report_json(parent, '2027-01-01', 1, 'serving')['quote']
        self.assertEqual([x['id'] for x in unknown['missingIngredients']], [absent['id']])
        self.assertIsNone(unknown['targetCost'])
        complete = self.report_json(parent, '2027-01-02', 1, 'serving')['quote']
        self.assertEqual(complete['targetCost'], '0.00')
        self.assertEqual(complete['missingIngredients'], [])
        self.assertEqual(self.book.saved(), before)

    def test_price_dates_immutable_and_repeated_same_price_no_rewrite(self):
        flour, _, base, _ = self.demo()
        before = self.state()
        exact = self.book.saved()
        price = {'revision': before['revision'], 'ingredientId': flour['id'], 'effectiveDate': '2027-01-05',
                 'packQuantity': '1', 'packUnit': 'kg', 'amount': '150.00'}
        self.assertEqual(self.json('POST', '/api/prices', price), before)
        conflict = self.json('POST', '/api/prices', {**price, 'amount': '150.01'}, 409)
        self.assertEqual(conflict['error'], 'price_conflict')
        self.assertEqual(self.book.saved(), exact)
        after = self.price(flour, '2027-02-01', 1, 'kg', '108.50')
        self.assertEqual(after['revision'], before['revision'] + 1)
        self.assertEqual(self.report_json(base, '2027-01-05', 1, 'serving')['quote']['batchCost'], '80.00')
        self.assertEqual(self.report_json(base, '2027-02-01', 1, 'serving')['quote']['batchCost'], '71.70')
        self.assertEqual(self.report(base, '2027-01-05', 1, 'serving',
                                     revision=before['revision']).status, 409)

    def test_last_cent_rounds_the_exact_scaled_total_not_presented_lines(self):
        bit = self.ingredient('Крошка с дробной себестоимостью', 'mass')
        self.price(bit, '2027-02-01', 2, 'g', '0.01')
        base = self.recipe('Две половины копейки', 3, 'serving', [
            line('ingredient', bit, 1, 'g'), line('ingredient', bit, 1, 'g')
        ])
        report = self.report_json(base, '2027-02-01', '1.5', 'serving')['quote']
        self.assertEqual(report['batchCost'], '0.01')
        self.assertEqual(report['targetCost'], '0.01') # exact .005 rounds HALF_UP
        sub = self.recipe('Три трети', 1, 'pc', [line('recipe', base, 1, 'serving') for _ in range(3)])
        nested = self.report_json(sub, '2027-02-01', 1, 'pc')['quote']
        self.assertEqual(nested['targetCost'], '0.01') # three individually displayed .00

    def test_real_transport_vs_independent_fraction_oracle(self):
        rng = random.Random(976031)
        flour = self.ingredient('Массовый образец', 'mass')
        juice = self.ingredient('Объёмный образец', 'volume')
        self.price(flour, '2026-12-01', '1.20', 'kg', '53.17')
        self.price(flour, '2027-01-01', 750, 'g', '47.99')
        self.price(juice, '2026-12-01', '0.750', 'l', '31.71')
        for n in range(8):
            fqty, jqty, f_loss, j_loss = rng.randrange(3, 399), rng.randrange(14, 177), rng.randrange(30), rng.randrange(30)
            count = rng.randrange(2, 8)
            half = Fraction(rng.randrange(1, count * 2), 2)
            half_text = f'{half.numerator // half.denominator}.{5 if half.denominator == 2 else 0}'
            base_rows = [line('ingredient', flour, fqty, 'g', f_loss),
                         line('ingredient', juice, f'0.{jqty:03d}', 'l', j_loss)]
            base = self.recipe(f'Фракционная основа {n}', count, 'serving', base_rows)
            derived = self.recipe(f'Производное {n}', '0.500', 'kg', [
                line('recipe', base, half_text, 'serving', 13),
                line('ingredient', juice, 3, 'ml', 17)
            ])
            for day, rate in [('2026-12-30', Fraction('53.17') / 1200), ('2027-01-01', Fraction('47.99') / 750)]:
                money_ml = Fraction('31.71') / 750
                cost = rate * fqty * 100 / (100 - f_loss) + money_ml * jqty * 100 / (100 - j_loss)
                derived_cost = cost / count * half * 100 / 87 + money_ml * 3 * 100 / 83
                amount_g = rng.randrange(1, 2000)
                snap = self.book.saved()
                report = self.report_json(derived, day, amount_g, 'g',
                                          comparison={'quantity': '0.25', 'unit': 'kg'})
                self.assertEqual(report['quote']['batchCost'], cents(derived_cost), (n, day))
                self.assertEqual(report['quote']['targetCost'], cents(derived_cost * amount_g / 500), (n, day))
                self.assertEqual(report['comparison']['targetCost'], cents(derived_cost / 2), (n, day))
                self.assertEqual(self.book.saved(), snap)

    def test_dimension_errors_and_cycle_never_commit(self):
        flour, _, base, addon = self.demo()
        source = self.state()
        exact = self.book.saved()
        regular = {'revision': source['revision'], 'name': 'Ещё один учебный продукт',
                   'yieldQuantity': '1', 'yieldUnit': 'pc'}
        for incompatible in [line('ingredient', flour, 1, 'ml'), line('recipe', base, 1, 'kg')]:
            self.json('POST', '/api/recipes', {**regular, 'items': [incompatible]}, 400)
        for qty, loss in [('0', '0'), ('-1', '0'), ('1', '100')]:
            self.json('POST', '/api/recipes', {**regular, 'items': [line('ingredient', flour, qty, 'g', loss)]}, 400)
        loop = {**regular, 'id': base['id'], 'name': base['name'],
                'yieldQuantity': '4', 'yieldUnit': 'serving', 'items': [line('recipe', addon, 1, 'pc')]}
        self.json('PATCH', '/api/recipes', loop, 400)
        broken = line('ingredient', flour, 1, 'g')
        broken['refId'] = '8a' * 16
        self.json('POST', '/api/recipes', {**regular, 'items': [broken]}, 400)
        self.assertEqual(self.report(base, '2027-01-04', 1, 'g').status, 400)
        self.assertEqual(self.state(), source)
        self.assertEqual(self.book.saved(), exact)

    def test_csv_attachment_normal_lines_readonly_and_stale_never_csv(self):
        _, _, base, _ = self.demo()
        source = self.book.saved()
        response = self.report(base, '2027-01-04', 1, 'serving', format='csv')
        self.assertEqual(response.status, 200, response.body[:300])
        self.assertIn('cost-recipe-quote.csv', response.headers['content-disposition'])
        table = list(csv.reader(io.StringIO(response.body.decode('utf-8-sig'))))
        self.assertGreaterEqual(len(table), 3)
        visible = '\n'.join(' '.join(row) for row in table)
        self.assertIn('2026-12-01', visible)
        self.assertIn('2027-01-04', visible)
        self.assertIn('18.50', visible)
        self.assertIn('Мука для тестовой серии', visible)
        self.assertEqual(self.book.saved(), source)
        current = self.state()
        self.ingredient('Не влияет на сохранённый рецепт', 'count')
        fail = self.report(base, '2027-01-04', 1, 'serving', revision=current['revision'], format='csv')
        self.assertEqual(fail.status, 409)
        self.assertEqual(fail.json()['error'], 'stale')
        self.assertNotIn('content-disposition', fail.headers)

    def test_single_currency_freezes_at_first_price_not_first_ingredient(self):
        initial = self.state()
        self.assertEqual(initial['currency'], 'RUB')
        x = self.ingredient('До выбора валюты', 'count')
        configured = self.change('PATCH', '/api/settings', currency='GBP')
        self.assertEqual(configured['currency'], 'GBP')
        self.price(x, '2026-12-13', 1, 'pc', '0.00')
        state = self.state()
        before = self.book.saved()
        response = self.book.api('PATCH', '/api/settings', {'revision': state['revision'], 'currency': 'EUR'})
        self.assertIn(response.status, (400, 409))
        self.assertEqual(self.state(), state)
        self.assertEqual(self.book.saved(), before)
        self.assertEqual(state['currency'], 'GBP')

    def test_backup_exact_isolated_restart_and_no_overwrite(self):
        _, _, base, _ = self.demo()
        before = self.book.saved()
        old_state = self.state()
        old_result = self.report_json(base, '2027-01-04', 1, 'serving')
        backup = self.http('GET', '/api/backup')
        self.assertIn('attachment', backup.headers.get('content-disposition', ''))
        self.assertEqual(backup.body, before[0])
        copy_path = self.folder / 'Резервная папка'
        copy_path.mkdir()
        copy_file = copy_path / 'Проверенная копия.json'
        copy_file.write_bytes(backup.body)
        restored_file = copy_path / 'Восстановлено отдельно.json'
        inspected = self.book.cli('inspect-backup', copy_file)
        self.assertEqual(inspected.returncode, 0, inspected.stderr)
        metadata = json.loads(inspected.stdout)
        self.assertEqual(metadata['revision'], old_state['revision'])
        restore = self.book.cli('restore-backup', copy_file, '--db', restored_file)
        self.assertEqual(restore.returncode, 0, restore.stderr)
        self.assertEqual(restored_file.read_bytes(), backup.body)
        denied = self.book.cli('restore-backup', copy_file, '--db', restored_file)
        self.assertNotEqual(denied.returncode, 0)
        self.assertEqual(restored_file.read_bytes(), backup.body)
        with RunningBook(restored_file) as other:
            quote = other.api('POST', QUOTE, {'revision': old_state['revision'], 'recipeId': base['id'],
                                'date': '2027-01-04', 'quantity': '1', 'unit': 'serving'})
            self.assertEqual(quote.json(), old_result)
            update = other.api('POST', '/api/ingredients', {'revision': old_state['revision'],
                               'name': 'Изменение только в копии', 'dimension': 'count'})
            self.assertEqual(update.status, 200, update.body[:250])
        self.assertEqual(copy_file.read_bytes(), backup.body)
        self.assertEqual(self.book.saved(), before)
        self.assertEqual(self.book.stop(), 0)
        self.book.start()
        self.assertEqual(self.state(), old_state)
        self.assertEqual(self.report_json(base, '2027-01-04', 1, 'serving'), old_result)
        self.assertEqual(self.book.saved(), before)
