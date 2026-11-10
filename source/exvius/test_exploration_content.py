#!/usr/bin/env python3
"""Tests for exploration missions: random encounters and gatherables."""
import unittest
from battle_content import field_mission_bundle, _default_index_source


class TestExplorationContent(unittest.TestCase):

    def test_earth_shrine_exploration_encounters_and_harvest(self):
        mid = '1110104'
        mission = {'qo3PECw6': mid}
        carrier = {'LhVz6aD2': [{}]}
        bundle = field_mission_bundle(carrier, mission)

        # 1. Battle groups in Bi6hVv34 should contain mob groups AND the scripted boss Belmodar (111010306)
        all_groups = {r['2fY1IomW'] for r in bundle.get('Bi6hVv34', [])}
        self.assertIn('111010401', all_groups)
        self.assertIn('111010429', all_groups)
        self.assertIn('111010306', all_groups)

        # 2. Random encounters table (6v0LPiRe)
        self.assertIn('6v0LPiRe', bundle)
        enc_rows = bundle['6v0LPiRe']
        self.assertTrue(len(enc_rows) > 0)

        # Boss Belmodar must NEVER appear in random encounters
        enc_group_ids = {r['2fY1IomW'] for r in enc_rows}
        self.assertNotIn('111010306', enc_group_ids)
        self.assertIn('111010401', enc_group_ids)

        # All random encounters must be escapable (14FMQseU == "0")
        for r in enc_rows:
            self.assertEqual(r['14FMQseU'], '0', f"Group {r['2fY1IomW']} must be escapable")
            self.assertIn(r['YzGa63QM'], ('1', '2'))
            self.assertTrue(r['xqartN26'], "Monster ID must not be empty")

        # 3. Step counter & encounter rate table (2Jtkc4Ar)
        self.assertIn('2Jtkc4Ar', bundle)
        step_rows = bundle['2Jtkc4Ar']
        self.assertEqual(len(step_rows), 2)
        zones = {r['YzGa63QM'] for r in step_rows}
        self.assertEqual(zones, {'1', '2'})
        for r in step_rows:
            self.assertEqual(r['qw8kK9Pc'], '1500')
            self.assertEqual(r['xHZj7Va5'], '12')

        # 4. Harvest points (vM21k0do)
        self.assertIn('vM21k0do', bundle)
        harvest_rows = bundle['vM21k0do']
        self.assertEqual(len(harvest_rows), 6)
        node_ids = {r['N3hB0CwE'] for r in harvest_rows}
        self.assertEqual(node_ids, {str(i) for i in range(1, 7)})
        for r in harvest_rows:
            self.assertEqual(r['9GIvAQC2'], '3')
            self.assertTrue(r['1Fa7rL5R'])

    def test_multiple_explorations_isolate_bosses(self):
        missions_and_bosses = {
            '1110104': {'111010306'},
            '1110105': {'111010430'},
            '1110204': {'111020313'},
            '1110206': {'111020314'},
            '1110304': {'111030315', '111030601'},
        }

        for mid, bosses in missions_and_bosses.items():
            mission = {'qo3PECw6': mid}
            bundle = field_mission_bundle({'LhVz6aD2': [{}]}, mission)

            self.assertIn('6v0LPiRe', bundle, f"Mission {mid} missing 6v0LPiRe")
            self.assertIn('2Jtkc4Ar', bundle, f"Mission {mid} missing 2Jtkc4Ar")
            self.assertIn('vM21k0do', bundle, f"Mission {mid} missing vM21k0do")

            enc_group_ids = {r['2fY1IomW'] for r in bundle['6v0LPiRe']}
            for boss in bosses:
                self.assertNotIn(boss, enc_group_ids, f"Boss {boss} should not be in random encounters for {mid}")

            # Verify Bi6hVv34 still carries the boss for scripted events
            all_groups = {r['2fY1IomW'] for r in bundle['Bi6hVv34']}
            for boss in bosses:
                self.assertIn(boss, all_groups, f"Boss {boss} must remain in Bi6hVv34 for {mid} map script")

    def test_exploration_mission_end_settlement(self):
        from unittest.mock import patch
        from ffbe_battle import mission_end_echo, _credit_mission_rewards
        from player_state import PlayerState
        from ffbe_state import State
        import json

        player = PlayerState.load('/nonexistent', slot='selftest-exploration')
        State.player = player
        player.currencies.update(gil=1000)

        # Exploration mission end request payload from client with combat exp/gil/drops
        mid = '1110104'
        req = {
            '09HRWXDf': [{
                'qo3PECw6': mid,
                'S4U09svH': '150',  # EXP
                'Wdi3MAs2': '250',  # Gil
                'xF9Sr1a6': '20:101000100:3,20:102000100:2',  # Harvest / Battle drops
            }]
        }
        raw_req = json.dumps(req)
        spec = {'09HRWXDf': [{'qo3PECw6': mid, 'kcb0tsM6': '0', '16LQuC5r': '0'}]}

        echoed = mission_end_echo(spec, raw_req)
        result_row = echoed['09HRWXDf'][0]
        self.assertEqual(result_row['16LQuC5r'], '250')
        self.assertEqual(result_row['xF9Sr1a6'], '20:101000100:3,20:102000100:2')

        with patch.object(PlayerState, '_can_credit', return_value=True):
            credited_spec = _credit_mission_rewards(raw_req, echoed, mid=mid)
        self.assertEqual(player.currencies['gil'], 1250)
        self.assertEqual(player.item_count(20, 101000100), 3)
        self.assertEqual(player.item_count(20, 102000100), 2)

    def test_exploration_bundle_repair_and_known_missions(self):
        from battle_content import ensure_battle_bundle, is_known_mission, resource_kind

        self.assertTrue(is_known_mission('1110104'))
        self.assertTrue(is_known_mission('1115004'))
        self.assertFalse(is_known_mission('1101'))
        self.assertFalse(is_known_mission('1002001'))

        carrier = {'jnw49dUq': {'LhVz6aD2': [{}]}}
        bundle = ensure_battle_bundle('1110104', None, authored=carrier)
        self.assertIsNotNone(bundle)
        self.assertIn('6v0LPiRe', bundle)
        self.assertIn('2Jtkc4Ar', bundle)
        self.assertIn('vM21k0do', bundle)
        self.assertTrue(len(bundle['6v0LPiRe']) > 0)
        self.assertEqual(bundle.get('1IfDqR4n', [{}])[0].get('qo3PECw6'), '1110104')

        # Even with a stale wave battle spec passed in, ensure_battle_bundle replaces it
        stale_spec = {'an6TB4WS': [{'qo3PECw6': '1115004'}], '1IfDqR4n': []}
        fixed_spec = ensure_battle_bundle('1115004', stale_spec, authored=carrier)
        self.assertIn('6v0LPiRe', fixed_spec)
        self.assertNotIn('an6TB4WS', fixed_spec)
        self.assertTrue(len(fixed_spec['6v0LPiRe']) > 0)


if __name__ == '__main__':
    unittest.main()
