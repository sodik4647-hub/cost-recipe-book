"""Independent high-precision decimal closed-form oracle on an exact DAG."""

from decimal import Decimal as D, ROUND_HALF_UP, localcontext
import random
import unittest

from cost_data import build_quote
from test_cost_data import ident, ingredient, line, pack, recipe, workspace


def q(value,den=100):
    return format(D(value)/den,'f')


def displayed(value):
    return format(value.quantize(D('0.01'),rounding=ROUND_HALF_UP),'f')


class DecimalIndependentOracle(unittest.TestCase):
    def test_seeded_dated_mixed_unit_diamond_cost_against_128_decimal_scenarios(self):
        params=random.Random(7120832)
        for index in range(128):
            with localcontext() as ctx:
                ctx.prec=105
                early,late=q(params.randint(15,100000)),q(params.randint(200,125000))
                volume_price=q(params.randint(75,150000))
                mass_pack=q(params.randint(150,1850),1000)
                volumes_pack=q(params.randint(250,2200),1000)
                net_mass=q(params.randint(20,33333),1000)
                net_volume=q(params.randint(300000,900000),1000)
                loss_mass=params.choice(('0','5','11.33','23.19','99.99'))
                loss_volume=params.choice(('1','15.07','29.99','0'))
                alpha,beta,extra,target=(q(params.randint(50,375),1000) for _ in range(4))
                top_yield=q(params.randint(100,300),100)
                selected='2026-10-19' if index%2==0 else '2026-10-20'
                data=workspace([
                    ingredient(1,'Мучной образец','mass',[pack('2026-10-20',mass_pack,'kg',late),
                                                        pack('2026-10-01',mass_pack,'kg',early)]),
                    ingredient(2,'Жидкий образец','volume',[pack('2026-10-01',volumes_pack,'l',volume_price)]),
                ],[
                    recipe(21,'Слой',qty='4',items=[line(1,net_mass,'g',loss_mass)]),
                    recipe(22,'Основной замес',qty='3',items=[line(21,alpha,'serving','9.03',kind='recipe'),
                                                           line(2,net_volume,'ml',loss_volume)]),
                    recipe(23,'Последний замес',qty=top_yield,items=[line(22,beta,'serving','1.13',kind='recipe'),
                                                                 line(21,extra,'serving','0',kind='recipe')]),
                ],currency=('RUB','USD','EUR','GBP')[index%4])
                # Expand the DAG into two leaf terms rather than recursively
                # calculating the same nodes as the implementation. All unit
                # powers are known from this generated test's declared units.
                leaf_price=D(early if index%2==0 else late)
                flour_leaf=leaf_price*D(net_mass)/((1-D(loss_mass)/100)*1000*D(mass_pack))
                liquid_leaf=D(volume_price)*D(net_volume)/((1-D(loss_volume)/100)*1000*D(volumes_pack))
                middle_coeff=D(beta)/(3*D('0.9887'))
                first_line=middle_coeff*(flour_leaf*D(alpha)/(4*D('0.9097'))+liquid_leaf)
                second_line=flour_leaf*D(extra)/4
                total=first_line+second_line
                unit=total/D(top_yield)
                scaled=unit*D(target)
                actual=build_quote(data,ident(23),selected,target,'serving')
                with self.subTest(case=index,currency=data['currency'],day=selected):
                    self.assertEqual((actual['batchCost'],actual['unitCost'],actual['targetCost']),
                                     (displayed(total),displayed(unit),displayed(scaled)))
                    self.assertEqual([x['batchCost'] for x in actual['rows']],[displayed(first_line),displayed(second_line)])
                    self.assertEqual(actual['rows'][0]['targetCost'],displayed(first_line*D(target)/D(top_yield)))
                    self.assertEqual(actual['missingIngredients'],[])
