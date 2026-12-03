from datetime import date, timedelta
import unittest

import numpy as np

from oilmm.curve_study import reconstruction_study


class CurveReconstructionTests(unittest.TestCase):
    def test_signed_linear_curves_and_future_marks(self):
        dates = [date(2020, 1, 1) + timedelta(days=i) for i in range(60)]
        rows = np.array([[-3000 + 137 * i + (i % 7) * step for step in range(4)]
                         for i in range(len(dates))])
        first = reconstruction_study(dates, rows, train_through=dates[29])
        self.assertLess(first["minimum_close_usd_per_barrel"], 0)
        self.assertLess(first["pca_rmse"], 1e-10)
        self.assertLess(first["linear_rmse"], 1e-10)
        rows[30:, 1] += 100
        second = reconstruction_study(dates, rows, train_through=dates[29])
        self.assertEqual(first["pca_training_variance_fraction"], second["pca_training_variance_fraction"])
        self.assertAlmostEqual(second["linear_rmse"], np.sqrt(.5))
        self.assertAlmostEqual(second["pca_rmse"], np.sqrt(.5))
        self.assertEqual(second["holdout_count"], 30)
