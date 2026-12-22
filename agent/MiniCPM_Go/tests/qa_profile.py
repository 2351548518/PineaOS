"""Check installed pet bridge against temporary data. No daemon calls or live profile."""

from pathlib import Path
import sys
import tempfile


def main():
    assert __debug__
    app = Path('/maixapp/apps/minicpm_go')
    sys.path.insert(0, str(app))
    import background
    import bridge54
    import companion54

    assert Path(companion54.__file__).resolve() == app / 'companion54.py'

    def service(route, **kwargs):
        assert route == 'timeline'
        return dict(session=dict(id='7'), events=[], jobs=[])

    def page(key='settings', arg='', text='', confirmed=False):
        return bridge54.handle(
            dict(sid="7", op="pet." + key, arg=arg, text=text, confirmed=confirmed, photo=""),
            service,
        )

    def settings(key='settings', arg='', **kw):
        s = page(key, arg, **kw)
        assert s['refresh'] == 'pet.settings' and '_pixels' not in s
        assert s['refresh_arg'].startswith('v2:') and len(s['rows']) == 7
        return s['rows']

    with tempfile.TemporaryDirectory(prefix='pinea-go-profile-') as temp:
        background.UI = Path(temp)
        for species in range(6):
            v = page('skin', str(species))
            assert int(v['refresh_arg'].split(':')[1]) == species
            assert int(page()['refresh_arg'].split(':')[1]) == species
            poses = [a['arg'] for a in v['rows'] if a['op'] == 'pet.show']
            assert len(set(poses)) == 16
            for pose in poses:
                assert len(page('show', pose)['_pixels']) == 76800
        for k, idx, labels in (
            ('theme', 1, ['随时间', '日间', '夜间']),
            ('size', 4, ['小', '标准', '大']),
        ):
            for i, label in enumerate(labels):
                assert settings(k, str(i))[idx]['hint'] == label
                assert settings()[idx]['hint'] == label
        for k, i in [('quiet', 0), ('overlay', 2), ('exclusive', 5)]:
            if k == 'exclusive':
                try:
                    settings(k)
                except ValueError:
                    pass
                else:
                    raise AssertionError('missing opt-in')
            assert settings(k, confirmed=k == 'exclusive')[i]['hint'] == '开'
            assert settings(k, confirmed=k == 'exclusive')[i]['hint'] == '关'
        assert settings('snooze')[3]['op'] == 'pet.visible'
        assert settings('visible')[3]['op'] == 'pet.snooze'
        assert settings('question', text='图' * 96)[6]['prefill'] == '图' * 96
        assert settings()[6]['prefill'] == '图' * 96
    print('PASS installed bridge: 6 pets, 96 poses, 7 settings, temporary profile only')


if __name__ == '__main__':
    main()
