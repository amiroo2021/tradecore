"""Execute from outside the source tree with the pilot wheel installed."""
import importlib.util
import unittest
from decimal import Decimal as D


class WheelMath(unittest.TestCase):
    def math(self):
        self.assertIsNotNone(importlib.util.find_spec('tradecore'), 'install the reviewed wheel first')
        from tradecore import ladder_math
        return ladder_math

    def children(self, distribution, **changes):
        args = dict(side='buy', distribution=distribution, order_count=3, total_volume=D('5'),
                    start_price=D('10'), end_price=D('8'), size_increment=D('1'), price_increment=D('0.5'))
        return self.math().build_ladder_children(**dict(args, **changes))

    def test_uniform_residual_and_vwap(self):
        self.assertEqual(self.children('uniform'), ([{'price':'10','size':'2'},{'price':'9','size':'2'},{'price':'8','size':'1'}], D('5'), D('9.2')))

    def test_gaussian_omits_zero_size(self):
        self.assertEqual(self.children('half_gaussian'), ([{'price':'9','size':'1'},{'price':'8','size':'4'}], D('5'), D('8.2')))

    def test_direction_error(self):
        with self.assertRaisesRegex(ValueError, '^INVALID_LADDER_DIRECTION$'):
            self.children('uniform', side='sell')

    def test_invalid_distribution(self):
        with self.assertRaisesRegex(ValueError, '^UNSUPPORTED_DISTRIBUTION$'):
            self.children('unknown')

    def test_zero_increment(self):
        with self.assertRaisesRegex(ValueError, '^INVALID_INCREMENT$'):
            self.math().quantize_to_increment(D('1'), D('0'))

    def test_half_up_midpoint(self):
        self.assertEqual(self.math().build_ladder_prices_linear(D('3'), D('2'), 1, D('1')), [D('3')])


if __name__ == '__main__':
    unittest.main()
