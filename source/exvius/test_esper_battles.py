import unittest
from unittest.mock import patch

import battle_content
import capture_server


class TestEsperBattles(unittest.TestCase):
    def setUp(self):
        capture_server.State.replies_path = 'source/server/responses.json'
        capture_server.reload_replies_if_changed()

    def test_resource_kind_classification(self):
        """Inferno Hollow Exploration is exploration, while Ifrit battles are boss battles."""
        self.assertEqual(battle_content.resource_kind('1115004'), 'exploration')
        self.assertIsNone(battle_content.resource_kind('1115005'))
        self.assertIsNone(battle_content.resource_kind('1115006'))
        self.assertIsNone(battle_content.resource_kind('1115007'))

    def test_ifrit_1star_bundle_contains_boss_data(self):
        """1★ Ifrit bundle (1115005) must contain battle group 111500511 and monster 301021000."""
        bundle = battle_content.ensure_battle_bundle('1115005', None, authored=capture_server.State.replies)
        self.assertIsNotNone(bundle)
        groups = [g['2fY1IomW'] for g in bundle.get('Bi6hVv34', [])]
        self.assertIn('111500511', groups)

        monsters = [m['xqartN26'] for m in bundle.get('wbet57nF', [])]
        self.assertIn('301021000', monsters)

        parts = [p['xqartN26'] for p in bundle.get('bV34YIJQ', [])]
        self.assertIn('301021000', parts)

        # Last wave in an6TB4WS must be Ifrit with boss BGM
        last_wave = bundle['an6TB4WS'][-1]
        self.assertEqual(last_wave['2fY1IomW'], '111500511')
        self.assertEqual(last_wave['6uIYE15X'], '111500502')
        self.assertEqual(last_wave['YS9kfCX7'], '400007')
        self.assertEqual(str(last_wave['J9gafF0t']), '1')

    def test_ifrit_2star_and_3star_bundles(self):
        """2★ and 3★ Ifrit battles must provide valid single-wave boss encounters."""
        # 2★
        b2 = battle_content.ensure_battle_bundle('1115006', None, authored=capture_server.State.replies)
        self.assertIsNotNone(b2)
        groups2 = [g['2fY1IomW'] for g in b2.get('Bi6hVv34', [])]
        self.assertIn('111500512', groups2)
        self.assertEqual(len(b2['an6TB4WS']), 1)
        self.assertEqual(b2['an6TB4WS'][0]['2fY1IomW'], '111500512')

        # 3★
        b3 = battle_content.ensure_battle_bundle('1115007', None, authored=capture_server.State.replies)
        self.assertIsNotNone(b3)
        groups3 = [g['2fY1IomW'] for g in b3.get('Bi6hVv34', [])]
        self.assertIn('111500513', groups3)
        self.assertEqual(len(b3['an6TB4WS']), 1)
        self.assertEqual(b3['an6TB4WS'][0]['2fY1IomW'], '111500513')

    def test_repair_old_broken_bundle(self):
        """Existing APKs with broken bundles missing 111500511 are repaired on the fly."""
        broken = {
            '1IfDqR4n': [],
            'an6TB4WS': [
                {'qo3PECw6': '1115005', '6v7y3QcJ': '1', 'gou39JeI': '2', '2fY1IomW': '111500501'},
                {'qo3PECw6': '1115005', '6v7y3QcJ': '4', 'gou39JeI': '2', '2fY1IomW': '111500401'}
            ],
            'Bi6hVv34': [{'2fY1IomW': '111500401', 'xqartN26': '201002000'}],
            'wbet57nF': [{'xqartN26': '201002000', 'G4L0YIB2': 'バーバラス'}],
            'bV34YIJQ': [],
            'Wp39QX52': [],
            'y35YvQjZ': []
        }
        repaired = battle_content.ensure_battle_bundle('1115005', broken, authored=capture_server.State.replies)
        groups = [g['2fY1IomW'] for g in repaired['Bi6hVv34']]
        self.assertIn('111500511', groups)
        self.assertEqual(repaired['an6TB4WS'][-1]['2fY1IomW'], '111500511')


if __name__ == '__main__':
    unittest.main()
