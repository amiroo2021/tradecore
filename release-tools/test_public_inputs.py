"""Offline bootstrap contract; only the HTTPS endpoint responses are fixtures."""
import copy
import hashlib
from http.client import HTTPMessage
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent))
import public_inputs as pi


def digest(data):
    return hashlib.sha256(data).hexdigest()


def service(repo, serial, *, compatible=True, immutable=True):
    tag = 'v0.1.0a' + str(serial)
    base = pi.API + pi.OWNER + '/' + repo
    rev = f'{serial:040x}'
    target = {'product': repo, 'tag': tag, 'revision': rev, 'target': pi.TARGET if compatible else 'other',
              'tradecore_sha256': pi.CORE_HASH}
    body = json.dumps(target).encode()
    url = f'https://github.com/{pi.OWNER}/{repo}/releases/download/{tag}/release-target.json'
    asset = {'name': 'release-target.json', 'state': 'uploaded', 'browser_download_url': url,
             'digest': 'sha256:' + digest(body)}
    release = {'tag_name': tag, 'immutable': immutable, 'draft': False, 'published_at': 'fixture', 'assets': [asset]}
    return release, {url: body, base + '/commits/' + tag: json.dumps({'sha': rev}).encode()}


class Inputs(unittest.TestCase):
    def test_compatible_not_head(self):
        for repo in ('kam', 'unitrade'):
            with self.subTest(repo=repo):
                base = pi.API + pi.OWNER + '/' + repo
                rows, responses = [], {}
                for i, compatible, immutable in [(5, True, True), (9, True, False), (8, False, True), (7, True, True)]:
                    row, data = service(repo, i, compatible=compatible, immutable=immutable)
                    rows.append(row); responses.update(data)
                responses[base + '/releases?per_page=30&page=1'] = json.dumps(rows).encode()
                def send(url, sink, limit):
                    sink.write(responses[url])
                with patch.object(pi, 'transfer', send):
                    self.assertEqual(pi.select_revision(repo, '/not/a/checkout'), f'{7:040x}')
                    responses[base + '/commits/v0.1.0a7'] = b'{"sha":"main"}'
                    with self.assertRaisesRegex(ValueError, 'commit mismatch'):
                        pi.select_revision(repo, None)
                    responses[rows[-1]['assets'][0]['browser_download_url']] += b' '
                    with self.assertRaisesRegex(ValueError, 'metadata digest'):
                        pi.select_revision(repo, None)

    def test_unpublished_or_missing_asset(self):
        with patch.object(pi, 'metadata', return_value=[]), self.assertRaisesRegex(ValueError, 'not authorized'):
            pi.select_revision('kam', None)
        release, _ = service('kam', 5)
        for key, value in [('draft', True), ('immutable', False), ('assets', [])]:
            bad = copy.deepcopy(release); bad[key] = value
            with self.assertRaises(ValueError):
                pi.asset(bad, 'kam', 'release-target.json')

    def test_https_boundaries(self):
        for url in ['http://files.pythonhosted.org/a', 'https://files.pythonhosted.org.example/a',
                    'https://github.com@invalid.example/a', 'file:///a']:
            with self.assertRaises(ValueError):
                pi.allowed(url)
        req = urllib.request.Request('https://github.com/fixture')
        for redirect in ['http://release-assets.githubusercontent.com/x', 'https://files.pythonhosted.org/x']:
            with self.assertRaises(ValueError):
                pi.Redirect().redirect_request(req, io.BytesIO(), 302, '', HTTPMessage(), redirect)

    def test_locked_namespaces_and_corrupt_rejection(self):
        files = {'product': {'one.whl': b'product'}, 'worker': {'two.whl': b'worker'},
                 'bootstrap': {'pip.whl': b'bootstrap'}}
        spec = {role: {name: digest(data) for name, data in group.items()} for role, group in files.items()}
        flat = {n: b for group in files.values() for n, b in group.items()}
        catalog = {'archives': {name: {'url': 'https://files.pythonhosted.org/' + name, 'sha256': digest(data)}
                                for name, data in flat.items()}}
        def send(url, sink):
            sink.write(flat[Path(url).name])
        with tempfile.TemporaryDirectory() as t, patch.object(pi, 'transfer', send):
            root = Path(t); house = root/'house'; house.mkdir()
            pi.populate(spec, catalog, {}, {}, house, root)
            self.assertEqual({str(p.relative_to(house)): p.read_bytes() for p in house.rglob('*') if p.is_file()},
                             {role+'/'+n: b for role, group in files.items() for n,b in group.items()})
            (root/spec['worker']['two.whl']).write_bytes(b'corrupt')
            second = root/'second'; second.mkdir()
            with self.assertRaisesRegex(ValueError, 'archive digest'):
                pi.populate(spec, catalog, {}, {}, second, root)
            bad = copy.deepcopy(catalog); del bad['archives']['pip.whl']
            with self.assertRaisesRegex(ValueError, 'inventory'):
                pi.populate(spec, bad, {}, {}, second, root)

    def test_acquire_atomic_success_and_corruption(self):
        # Use a tiny temporary product manifest and independent release/checkout doubles.
        # The subprocess manifest call, four-level paths, download checks and cache publish are real.
        for repo in ('kam', 'unitrade'):
            with self.subTest(repo=repo), tempfile.TemporaryDirectory() as t:
                root = Path(t); checkout = root/'checkout'; installer = checkout/'installer'
                (installer/'release-lock').mkdir(parents=True)
                core_bytes = b'fixture-core'; core_hash = digest(core_bytes)
                pip_bytes = b'fixture-pip'; pip_hash = digest(pip_bytes)
                spec = {'product': {pi.CORE: core_hash}, 'worker': {}, 'bootstrap': {'pip.whl': pip_hash}}
                (installer/'release_provision.py').write_text('def manifest(): return ' + repr(spec))
                (checkout/'RELEASE.json').write_text(json.dumps({'product': repo}))
                (installer/'release-lock/gateway.json').write_text('{}')
                url = 'https://files.pythonhosted.org/fixture/pip.whl'
                (installer/'public-catalog.json').write_text(json.dumps({'archives': {'pip.whl':
                     {'url': url, 'sha256': pip_hash}}}))
                core = {'url': 'https://github.com/fixture/core', 'sha256': core_hash}
                responses = {url: pip_bytes, core['url']: core_bytes}
                with patch.object(pi, 'select_revision', return_value='a'*40), patch.object(pi, 'clean') as clean, \
                        patch.object(pi, 'admin'), patch.object(pi, 'CORE_HASH', core_hash), \
                        patch.object(pi, 'core_asset', return_value=core), \
                        patch.object(pi, 'transfer', lambda url,sink: sink.write(responses[url])):
                    cache = pi.acquire(repo, checkout, root/'result')
                    self.assertEqual(clean.call_count, 2)
                    self.assertEqual((cache/'product'/pi.CORE).read_bytes(), core_bytes)
                    self.assertEqual((cache/'bootstrap/pip.whl').read_bytes(), pip_bytes)
                    with self.assertRaisesRegex(ValueError, 'already exists'):
                        pi.acquire(repo, checkout, cache)
                    responses[url] = b'truncated'
                    with self.assertRaisesRegex(ValueError, 'archive digest'):
                        pi.acquire(repo, checkout, root/'fail')
                    self.assertFalse((root/'fail').exists())
                    self.assertEqual({p.name for p in root.iterdir()}, {'checkout', 'result'})

    def test_wrong_tool_before_execution(self):
        record = {'url': 'https://github.com/fixture', 'sha256': digest(b'approved')}
        with tempfile.TemporaryDirectory() as t, patch.object(pi, 'transfer', lambda u, f: f.write(b'wrong')), \
                self.assertRaisesRegex(ValueError, 'digest mismatch'):
            pi.build_tools({'build_python': record}, Path(t))

    def test_derived_wheel_not_upstream_hash(self):
        source = b'sdist'; name = 'derived.whl'; expected = digest(b'wheel')
        cat = {'archives': {name: {'kind': 'sdist', 'sha256': expected, 'source_sha256': digest(source),
                                  'url': 'https://files.pythonhosted.org/src.tar.gz'}}}
        with tempfile.TemporaryDirectory() as t, patch.object(pi, 'transfer', lambda u,f: f.write(source)), \
                patch.object(pi, 'build_tools', return_value=None), \
                patch.object(pi, 'build_sdist', side_effect=lambda a,n,t,tools,dst: dst.write_bytes(b'bad wheel')):
            root = Path(t); house = root/'house';house.mkdir()
            with self.assertRaisesRegex(ValueError, 'final artifact'):
                pi.populate({'worker': {name:expected}}, cat, {}, {}, house, root)


if __name__ == '__main__':
    unittest.main()
