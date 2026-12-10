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


class Inputs(unittest.TestCase):
    def test_tag_selection(self):
        with patch.object(pi, 'git_tags', return_value={'v0.1.0a6':'a'*40,'v0.1.0a8':'b'*40},create=True), patch.object(pi, 'git_manifest', create=True) as manifest, patch.object(pi,'transfer',side_effect=AssertionError('unexpected HTTPS release lookup')):
            manifest.side_effect=lambda repo, rev: {'product':repo,'target':pi.TARGET,'release_series':'0.1.0a8' if rev=='b'*40 else '0.1.0a6','wheel_sha256':'0'*64 if rev=='b'*40 else pi.CORE_HASH}
            self.assertEqual(pi.select_revision('kam',None),'a'*40)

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
                        patch.object(pi, 'core_asset', return_value=core_bytes), \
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
