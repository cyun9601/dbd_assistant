import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import update_en_from_wiki as wiki
import update_patchnotes_from_steam as steam
import nightlight
from data_corrections import apply_corrections

ROOT = Path(__file__).resolve().parents[1]


def read(name):
    return json.loads((ROOT / name).read_text(encoding='utf-8'))


class PatchParserTests(unittest.TestCase):
    def test_steam_pagination_and_legacy_lists(self):
        pages = [{'events': [{'gid': i} for i in range(20)]}, {'events': [{'gid': 20}]}]
        with patch.object(steam, 'fetch', side_effect=map(json.dumps, pages)) as get:
            self.assertEqual(len(list(steam.fetch_events(50))), 21)
            self.assertIn('offset=20&count=20', get.call_args.args[0])
        blocks = steam.to_blocks('Intro\n[h2]Fixes[/h2][list][*]A\n[*]B[list][*]C[/list][/list]')
        self.assertEqual([b['html'] for b in blocks], ['Intro', 'Fixes', 'A', 'B', 'C'])
        self.assertEqual([b.get('lvl') for b in blocks], [None, None, 0, 0, 1])
        self.assertRegex('5.7.0 | Public Test Build', steam.PTB_RE)
        self.assertRegex('3.2.0 | PLAYER TEST BUILD', steam.PTB_RE)

    def test_translation_is_preserved_only_for_unchanged_text(self):
        article = {'id': '1', 'title': '8.0.2', 'title_ko': '패치',
                   'blocks': [{'html': 'Kept', 'ko': '유지'}, {'html': 'Before', 'ko': '변경 전'}]}
        event = {'gid': '1', 'event_name': '8.0.2', 'rtime32_start_time': 1700000000,
                 'announcement_body': {'body': '[p]Kept[/p][p]After[/p]'}}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, 'patchnotes.json')
            path.write_text(json.dumps({'patches': [article]}), encoding='utf8')
            with patch.object(steam, 'HERE', tmp), patch.object(steam, 'perk_index', return_value={}), \
                    patch.object(steam, 'fetch_events', return_value=[event]):
                steam.main()
            result = json.loads(path.read_text(encoding='utf8'))['patches'][0]
        self.assertEqual(result['title_ko'], '패치')
        self.assertEqual(result['blocks'][0]['ko'], '유지')
        self.assertNotIn('ko', result['blocks'][1])

    def test_hotfix_suffix_is_preserved(self):
        self.assertEqual(steam.VERSION_RE.search('10.1.2a | Patch Notes')[1], '10.1.2a')

    def test_live_balance_announcements_without_version_numbers(self):
        self.assertRegex('Live Balance Update | January 7, 2027', steam.NOTE_TITLE_RE)
        self.assertNotRegex('Developer Update | December 2026', steam.NOTE_TITLE_RE)
        notes = {p['date']: p for p in read('patchnotes.json')['patches']}
        for date, version in [('2026-12-10', '10.3.2a'), ('2026-12-17', '10.3.2b')]:
            note = notes[date]
            self.assertRegex(note['title'], steam.NOTE_TITLE_RE)
            self.assertEqual(steam.BALANCE_VERSIONS[note['id']], version)
            self.assertEqual(note['version'], version)
            self.assertFalse(note['ptb'])
            self.assertEqual(note['perk_updates'], [])

    def test_reworks_inline_descriptions_and_subheadings(self):
        body = ('[h3][b]Perk Updates[/b][/h3][h3][b]Survivor perks[/b][/h3]'
                '[list][*][p][b]Small Game[/b] [i](Rework)[/i][/p][/*]'
                '[*][p][b]Vigil [/b]All Survivors recover faster.[/p][/*][/list]'
                '[h2]Bug Fixes[/h2][list][*][p][b]Adrenaline[/b][/p][/*][/list]')
        self.assertEqual(steam.perks_changed(steam.to_blocks(body), steam.perk_index()),
                         ['Small_Game', 'Vigil'])

    def test_live_hotfix_changes_are_detected(self):
        note = next(p for p in read('patchnotes.json')['patches'] if p['version'] == '10.1.1')
        self.assertEqual(set(note['perk_updates']), {'RepressedAlliance', 'Vigil'})


class PendingTransitionTests(unittest.TestCase):
    def test_old_ptb_without_a_matching_live_announcement_is_not_upcoming(self):
        data = {'patches': [
            {'version': '10.3.2b', 'ptb': False, 'date': '2026-12-17'},
            {'version': '5.7.0', 'ptb': True, 'perk_updates': ['old']}]}
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, 'patchnotes.json').write_text(json.dumps(data), encoding='utf8')
            with patch.object(wiki, 'HERE', tmp), patch.object(wiki, 'TODAY', '2026-12-27'), \
                    patch.object(wiki, 'patch_release_date') as lookup:
                self.assertEqual(wiki.pending_perk_updates(), {})
                lookup.assert_not_called()

    def test_previous_release_is_promoted_before_next_ptb(self):
        perk = {'name': '퍽', 'owner': '공용', 'desc_text': '옛 설명',
                'desc_html': '옛 설명', 'desc_html_en': 'old', 'desc_text_en': 'old',
                'upcoming': True, 'upcoming_patch': '10.1.0', 'upcoming_date': '2026-08-25',
                'pending': {'desc_html': '현재 설명', 'desc_text': '현재 설명',
                            'desc_html_en': 'live', 'desc_text_en': 'live'}}
        self.assertTrue(wiki.promote_pending(perk, today='2026-09-21'))
        wiki.set_pending(perk, 'next', '10.2.0')
        self.assertEqual(perk['desc_text'], '현재 설명')
        self.assertEqual(perk['desc_text_en'], 'live')
        self.assertEqual(perk['pending']['desc_text_en'], 'next')
        self.assertEqual(perk['pending']['desc_text'], '')

    def test_changed_ptb_source_invalidates_old_translation(self):
        perk = {'upcoming_patch': '10.2.0', 'pending': {
            'desc_text_en': 'old PTB', 'desc_html': '옛 번역', 'desc_text': '옛 번역'}}
        wiki.set_pending(perk, 'new PTB', '10.2.0')
        self.assertEqual(perk['pending']['desc_text'], '')

    def test_unchanged_ptb_preserves_translation(self):
        perk = {'upcoming_patch': '10.2.0', 'pending': {
            'desc_text_en': 'PTB', 'desc_html': '번역', 'desc_text': '번역'}}
        wiki.set_pending(perk, '<b>PTB</b>', '10.2.0')
        self.assertEqual(perk['pending']['desc_text'], '번역')

    def test_live_notes_prevent_false_upcoming_when_dates_unavailable(self):
        data = {'patches': [
            {'version': '10.1.0', 'ptb': True, 'perk_updates': ['old']},
            {'version': '10.1.0', 'ptb': False, 'date': '2026-08-25'},
            {'version': '10.2.0', 'ptb': True, 'perk_updates': ['new']},
        ]}
        with tempfile.TemporaryDirectory(dir=ROOT / 'build') as tmp:
            Path(tmp, 'patchnotes.json').write_text(json.dumps(data), encoding='utf-8')
            with patch.object(wiki, 'HERE', tmp), patch.object(wiki, 'TODAY', '2026-09-21'), \
                    patch.object(wiki, 'patch_release_date', return_value=None):
                self.assertEqual(wiki.pending_perk_updates(), {'new': '10.2.0'})


class NightLightTests(unittest.TestCase):
    def test_live_maps_use_current_chapter_and_ignore_zero_samples(self):
        data = {'start': '2026-11-24T16:04:00Z', 'end': '2026-12-26T16:00:00Z', 'maps': [
            {'id': 1, 'matches': 0}, {'id': 68, 'matches': 653, 'kill_rate': 56.01}]}
        with patch.object(nightlight, '_get', side_effect=['Since <!-- -->10.4.0', json.dumps({'data': data})]) as get:
            result = nightlight.fetch_map_stats()
            self.assertIn('maps?patch=10.4.0', get.call_args.args[0])
            self.assertEqual(result['maps'], [dict(data['maps'][1], survival=43.99)])
        data['maps'][1]['kill_rate'] = None
        with patch.object(nightlight, '_get', side_effect=['Since 10.4.0', json.dumps({'data': data})]):
            with self.assertRaises(ValueError):
                nightlight.fetch_map_stats()

    def test_cached_map_names_and_rates(self):
        names = read('map_names.json')
        rows = read('map_stats.json')['maps']
        self.assertTrue(rows)
        self.assertEqual(len(rows), len({m['id'] for m in rows}))
        for row in rows:
            name = names[str(row['id'])]
            self.assertTrue(all(name[field] for field in ('name', 'name_en', 'realm', 'realm_en')))
            self.assertAlmostEqual(row['kill_rate'] + row['survival'], 100)
            self.assertGreater(row['matches'], 0)


class UpdatedDatasetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.perks = read('perks.json')
        cls.notes = read('patchnotes.json')
        cls.by_id = {p['id']: p for p in cls.perks}

    def test_chucky_public_and_licensed_names_share_perk_ids(self):
        index = steam.perk_index()
        glossary = read('glossary.json')['chucky_general_perks']
        for pid, nl_id, name, old_ko, old_en in [
            ('K34P01', 244, 'Hex: Eye for an Eye', '주술: 같이 놀자', 'Hex: Two Can Play'),
            ('K34P02', 245, 'One-Track Mind', '영원한 친구', "Friends 'til the End"),
            ('K34P03', 246, 'Gaining Steam', '건전지 포함', 'Batteries Included'),
        ]:
            with self.subTest(pid=pid):
                p = self.by_id[pid]
                self.assertEqual((p['name'], p['name_en']), (glossary[name], name))
                self.assertEqual((p['owner'], p['owner_en']), ('public', 'public'))
                self.assertEqual(p['nl_id'], nl_id)
                self.assertEqual(p['former_names'][0], old_ko)
                self.assertEqual(p['former_names_en'][0], old_en)
                self.assertIn('처키', p['aliases'])
                self.assertTrue((ROOT / p['icon_file']).is_file())
                for variant in (name, old_en):
                    self.assertEqual(index[steam.nkey(variant)], pid)

    def test_archive_preserves_english_and_korean_blocks(self):
        notes = self.notes['patches']
        self.assertEqual(len(notes), len({p['id'] for p in notes}))
        self.assertTrue({'1.0.1', '8.7.2', '9.4.2', '10.3.2b'} <= {p['version'] for p in notes})
        self.assertGreater(len(next(p for p in notes if p['version'] == '8.7.2')['blocks']), 20)
        for p in notes:
            self.assertTrue(p['title_ko'] and p['title'] and p['blocks'])
            for b in p['blocks']:
                self.assertTrue(b['html'] and b['ko'].strip(), p['title'])
                self.assertNotRegex(b['ko'], r'ZX[A-Z]')

    def test_10_2_0_live_notes_are_collected_and_pending_descriptions_promoted(self):
        live = next(p for p in self.notes['patches'] if p['version'] == '10.2.0' and not p['ptb'])
        ptb = next(p for p in self.notes['patches'] if p['version'] == '10.2.0' and p['ptb'])
        self.assertEqual((live['title'], live['date']), ('10.2.0 | Mid-Chapter', '2026-10-06'))
        self.assertEqual(len(live['perk_updates']), 58)
        self.assertEqual(set(live['perk_updates']), set(ptb['perk_updates']))
        self.assertTrue(set(live['perk_updates']) <= set(live['perk_ids']))
        # 정식 출시 → 예정 표시·예정본이 하나도 남지 않고, 변경 퍽 58개 모두 양쪽 설명을 가진다
        for p in self.perks:
            for k in ('upcoming', 'upcoming_kind', 'upcoming_patch', 'upcoming_date', 'pending'):
                self.assertNotIn(k, p, (p['id'], k))
        for pid in live['perk_updates']:
            for field in ('desc_html', 'desc_text', 'desc_html_en', 'desc_text_en'):
                self.assertTrue(self.by_id[pid][field], (pid, field))

    def test_promoted_descriptions_follow_the_live_notes_not_the_ptb(self):
        # 정식 노트에서 PTB와 달라진 수치. 위키는 아직 PTB 기준이라 영어는 data_corrections.json 으로 보정한다.
        expect = {
            'Bitter_Murmur': (['10초', '16/18/20'], ['10 seconds', '16/18/20']),
            'Dark_Sense': (['20미터', '13/14/15', '32미터 이내의 판자'], ['20 metres', '13/14/15', 'within 32 metres']),
            'S46P01': (['30/35/40'], ['30/35/40', '60/70/80']),
            'S30P02': (['30/35/40'], ['30/35/40']),
            'K40P01': (['70/80/90'], ['70/80/90']),
            'Hex_Thrill_Of_The_Hunt': (['4/5/6'], ['4/5/6', '20/25/30']),
            'InTheDark': (['2/3/4'], ['2/3/4']),
            'K32P03': (['8% 신속'], ['+8 %']),
            'Premonition': (['55/50/45'], ['55/50/45']),
            'S49P01': (['10% 증가'], ['+10 %']),
        }
        for pid, (ko, en) in expect.items():
            for needle in ko:
                self.assertIn(needle, self.by_id[pid]['desc_text'], (pid, needle))
            for needle in en:
                self.assertIn(needle, self.by_id[pid]['desc_text_en'], (pid, needle))
        self.assertNotIn('100%', self.by_id['S49P01']['desc_text'])
        self.assertNotIn('잃습니다', self.by_id['StakeOut']['desc_text'])
        self.assertNotIn('on miss', self.by_id['StakeOut']['desc_text_en'])
        # 이전 패치 데이터와 섞이지 않았는지
        self.assertIn('20/25/30', self.by_id['Vigil']['desc_text'])
        self.assertIn('24', self.by_id['K30P01']['desc_text'])
        self.assertIn('40/35/30', self.by_id['RepressedAlliance']['desc_text'])

    def test_ptb_to_live_developer_update_is_reflected_in_live_descriptions(self):
        by_id = self.by_id
        borrowed = by_id['BorrowedTime']          # 정식에서 리워크 철회 → 라이브 설명 유지
        self.assertIn('Endurance', borrowed['desc_text_en'])
        self.assertNotIn('Deep Wound', borrowed['desc_text_en'])
        self.assertIn('인내', borrowed['desc_text'])
        burden = by_id['S45P03']                  # 전체 비활성화 조건 삭제
        self.assertNotIn('deactivated', burden['desc_text_en'])
        self.assertNotIn('비활성화', burden['desc_text'])
        self.assertIn('160/140/120', burden['desc_text'])
        tinh = by_id['This_Is_Not_Happening']     # 대성공 구역 증가 삭제
        self.assertNotIn('Great', tinh['desc_text_en'])
        self.assertNotIn('대성공', tinh['desc_text'])
        self.assertIn('150/175/200', tinh['desc_text'])
        windows = by_id['WindowsOfOpportunity']   # 위키 오타(40/35/30 seconds) → 24미터
        self.assertIn('within 24 metres', windows['desc_text_en'])
        self.assertNotIn('Pallets', windows['desc_text_en'])
        self.assertIn('24미터', windows['desc_text'])

    def test_terrifier_perks_and_december_hotfix(self):
        chapter = next(p for p in self.notes['patches'] if p['version'] == '10.3.0' and not p['ptb'])
        hotfix = next(p for p in self.notes['patches'] if p['version'] == '10.3.1' and not p['ptb'])
        new = {p['id'] for p in self.perks if p['owner_en'] in ('The Terrifier', 'Sienna Shaw')}
        self.assertEqual(len(new), 6)
        self.assertEqual(set(chapter['perk_updates']), new | {
            'Dark_Sense', 'Calm_Spirit', 'Slippery_Meat', 'K36P03', 'Monstrous_Shrine', 'K41P01', 'Whispers'})
        self.assertEqual(hotfix['perk_updates'], ['Best_Gift_Ever'])
        idx = steam.perk_index()
        for note in (chapter, hotfix, next(p for p in self.notes['patches'] if p['version'] == '10.2.2')):
            self.assertEqual(steam.perks_changed(note['blocks'], idx), note['perk_updates'])
        for pid, ko, en in [
            ('Best_Gift_Ever', '판자로 살인마를 기절', 'Pallet-stunning'),
            ('Kill_Spree', '12/16/20', '12/16/20'),
            ('Dark_Sense', '최대 5개', '5 Tokens'),
            ('K36P03', '기본 공격을 적중', 'successful basic-attack'),
            ('Monstrous_Shrine', '20/25/30초', '20/25/30 seconds'),
        ]:
            self.assertIn(ko, self.by_id[pid]['desc_text'])
            self.assertIn(en, self.by_id[pid]['desc_text_en'])
        self.assertEqual(set(read('tags.json')['perks']), set(self.by_id))

    def test_december_balance_followup_and_addons(self):
        killers = {k['id']: k for k in read('killers.json')}
        for kid, ko, en in [
            ('The_Legion', '5.4m/s', '5.4 m/s'),
            ('The_Legion', '14초', '14 seconds'),
            ('The_Judgment', '45초 동안 광신', '45 seconds after sending'),
            ('The_Judgment', '7초의 재사용', '7 second cool-down'),
            ('The_Mastermind', '0.55초', '0.55 seconds'),
            ('The_Wraith', '1.1초', '1.1 seconds'),
            ('The_Skull_Merchant', '20초 동안 비활성화', '20 seconds'),
            ('The_Skull_Merchant', '45초의 배터리', 'Battery life of 45 seconds'),
            ('The_Skull_Merchant', '4초 동안 살인마 직감', 'Killer Instinct for 4 seconds'),
            ('The_Terrifier', '재사용 대기시간 8초', '8 second cool-down'),
        ]:
            self.assertIn(ko, killers[kid]['power_text'], kid)
            self.assertIn(en, killers[kid]['power_text_en'], kid)
        addons = {a['id']: a for a in read('addons.json')}
        for aid, ko, en in [('Duct_Tape', '3초 감소', '-3 seconds'),
                            ('Wacky_Jacks', '최대 4', 'to 4 points'),
                            ('Never-Sleep_Pills', '0.6m/s 감소', '-0.6 m/s')]:
            self.assertIn(ko, addons[aid]['desc_text'], aid)
            self.assertIn(en, addons[aid]['desc_text_en'], aid)

    def test_live_changes_are_ignored_once_the_patch_is_released(self):
        self.assertEqual(wiki.live_changes('10.2.0', 'BorrowedTime', released={'10.2.0'}), (None, None))
        self.assertEqual(wiki.live_changes('10.2.0', 'Vigil'), (None, None))
        change = {'drop': [('deactivated', '비활성화')], 'replace': [('is', 'was'), ('이', '가')]}
        self.assertEqual(wiki.edit_lines('• A is x.<br>• B is deactivated.', change, 0), '• A was x.')
        self.assertEqual(wiki.edit_lines('이 줄<br>비활성화 줄', change, 1), '가 줄')

    def test_ids_icons_and_relationships_remain_valid(self):
        killers, addons = read('killers.json'), read('addons.json')
        self.assertEqual((len(self.perks), len(killers), len(addons)), (327, 45, 900))
        for data in (self.perks, killers, addons):
            self.assertEqual(len(data), len({p['id'] for p in data}))
            for p in data:
                for field in ('icon_file', 'portrait_file', 'power_icon'):
                    if p.get(field):
                        self.assertTrue((ROOT / p[field]).is_file(), p[field])
        addon_ids = {a['id'] for a in addons}
        killer_ids = {k['id'] for k in killers}
        for killer in killers:
            self.assertEqual(len(killer['addon_ids']), 20)
            self.assertTrue(set(killer['addon_ids']) <= addon_ids)
        self.assertTrue(all(a['killer_id'] in killer_ids for a in addons))

    def test_official_corrections_are_idempotent_and_detect_upstream_changes(self):
        for kind in ('perks', 'killers'):
            for p in read(kind + '.json'):
                before = copy.deepcopy(p)
                apply_corrections(p, kind)
                self.assertEqual(p, before)
        p = copy.deepcopy(next(p for p in self.perks if p['id'] == 'Celestial_Witness'))
        p['desc_text_en'] = 'Unexpected new upstream revision'
        with self.assertRaisesRegex(ValueError, '재검토'):
            apply_corrections(p, 'perks')


if __name__ == '__main__':
    unittest.main()
